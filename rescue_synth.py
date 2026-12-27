"""Build the 2027 rescue arena and render a YOLOv5 detection dataset."""

import argparse
import colorsys
import datetime as dt
import hashlib
import json
import math
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

import bpy
import bpy_extras
from mathutils import Vector


ROOT = Path(__file__).resolve().parent
DATASET_PATH = ROOT / "projects" / "cli-run"
IMAGE_WIDTH = 640
IMAGE_HEIGHT = 480
CLASS_NAMES = ["ordinary_supply", "core_supply", "casualty", "hazard"]
SAFETY_CLASS_NAMES = ["red_safety_zone", "blue_safety_zone"]
CLASS_SPECS = [
    ("ordinary_supply", 0, 8, "cube", 0.04, (0.001821, 0.287441, 0.074214, 1.0)),
    ("core_supply", 1, 4, "tetrahedron", 0.04, (0.002428, 0.003035, 0.004025, 1.0)),
    ("casualty", 2, 4, "box", (0.08, 0.04, 0.04), (0.896269, 0.063010, 0.0, 1.0)),
    ("hazard", 3, 4, "cube", 0.04, (0.111932, 0.508881, 0.708376, 1.0)),
]


def make_material(name, color, roughness=0.88, metallic=0.0):
    material = bpy.data.materials.new(name)
    material.diffuse_color = color
    material.use_nodes = True
    shader = next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
    if shader is None:
        shader = material.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
    for socket in shader.inputs:
        if socket.identifier == "Base Color":
            socket.default_value = color
        elif socket.identifier == "Roughness":
            socket.default_value = roughness
        elif socket.identifier == "Metallic":
            socket.default_value = metallic
        elif socket.identifier == "Specular IOR Level":
            socket.default_value = 0.22
    return material


def hex_to_linear_rgba(color):
    value = color.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"颜色需要使用 #RRGGBB 格式：{color}")
    channels = [int(value[index:index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4 for channel in channels]
    return (*linear, 1.0)


def hex_to_srgb_rgb(color):
    value = color.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"颜色需要使用 #RRGGBB 格式：{color}")
    return tuple(int(value[index:index + 2], 16) / 255 for index in (0, 2, 4))


def srgb_to_linear_rgba(rgb):
    linear = [channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4 for channel in rgb]
    return (*linear, 1.0)


def apply_target_colors(config):
    target_material_names = (
        "target_ordinary_green",
        "target_core_black",
        "target_casualty_orange",
        "target_hazard_blue",
    )
    material_colors = list(zip(target_material_names, config.get("target_colors", [])))
    material_colors.extend(zip(("safe_red", "safe_blue"), config.get("safety_colors", [])))
    for material_name, color in material_colors:
        material = bpy.data.materials.get(material_name)
        if material is None:
            continue
        rgba = hex_to_linear_rgba(color)
        material.diffuse_color = rgba
        for node in material.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                node.inputs["Base Color"].default_value = rgba
            elif node.type == "VALTORGB" and node.name == "Target Color Variation":
                node.color_ramp.elements[0].color = tuple(channel * 0.92 for channel in rgba[:3]) + (rgba[3],)
                node.color_ramp.elements[1].color = tuple(channel * 1.05 for channel in rgba[:3]) + (rgba[3],)


def vary_target_color(base_rgb, rng, noise_percent):
    if noise_percent <= 0:
        return base_rgb
    hue, saturation, value = colorsys.rgb_to_hsv(*base_rgb)
    strength = min(0.25, noise_percent / 100)
    hue = (hue + rng.uniform(-0.12, 0.12) * strength) % 1.0
    saturation = max(0.0, min(1.0, saturation + rng.uniform(-1.0, 1.0) * strength))
    value = max(0.005, min(1.0, value + rng.uniform(-1.5, 1.5) * strength))
    return colorsys.hsv_to_rgb(hue, saturation, value)


def set_target_color_noise(targets, config, rng):
    colors = [hex_to_srgb_rgb(color) for color in config.get("target_colors", [])]
    noise_percent = float(config.get("color_noise_percent", 6.0))
    if len(colors) != len(CLASS_SPECS):
        return
    for target in targets:
        class_id = int(target.get("class_id", -1))
        if not 0 <= class_id < len(colors) or not target.data.materials:
            continue
        material = target.data.materials[0]
        if not target.get("per_instance_material"):
            material = material.copy()
            material.name = f"{material.name}_{target.name}"
            target.data.materials[0] = material
            target["per_instance_material"] = True
        varied_rgb = vary_target_color(colors[class_id], rng, noise_percent)
        varied_rgba = srgb_to_linear_rgba(varied_rgb)
        material.diffuse_color = varied_rgba
        for node in material.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                node.inputs["Base Color"].default_value = varied_rgba
            elif node.type == "VALTORGB" and node.name == "Target Color Variation":
                node.color_ramp.elements[0].color = tuple(channel * 0.92 for channel in varied_rgba[:3]) + (1.0,)
                node.color_ramp.elements[1].color = tuple(min(1.0, channel * 1.05) for channel in varied_rgba[:3]) + (1.0,)


def add_floor_texture(material):
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    shader = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
    coordinates = nodes.new("ShaderNodeTexCoord")
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 185.0
    noise.inputs["Detail"].default_value = 2.0
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.24, 0.245, 0.24, 1.0)
    ramp.color_ramp.elements[1].color = (0.29, 0.295, 0.29, 1.0)
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.18
    bump.inputs["Distance"].default_value = 0.00032

    links.new(coordinates.outputs["Generated"], noise.inputs["Vector"])
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], shader.inputs["Base Color"])
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], shader.inputs["Normal"])


def add_surface_grain(material):
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    shader = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
    coordinates = nodes.new("ShaderNodeTexCoord")
    object_info = nodes.new("ShaderNodeObjectInfo")
    noise = nodes.new("ShaderNodeTexNoise")
    noise.noise_dimensions = "4D"
    noise.inputs["Scale"].default_value = 32.0
    noise.inputs["Detail"].default_value = 2.0
    noise.inputs["Roughness"].default_value = 0.68
    links.new(object_info.outputs["Random"], noise.inputs["W"])
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.name = "Target Color Variation"
    base_color = tuple(shader.inputs["Base Color"].default_value)
    ramp.color_ramp.elements[0].color = tuple(channel * 0.92 for channel in base_color[:3]) + (base_color[3],)
    ramp.color_ramp.elements[1].color = tuple(channel * 1.05 for channel in base_color[:3]) + (base_color[3],)

    layer_coordinates = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coordinates.outputs["Generated"], layer_coordinates.inputs["Vector"])
    layer_frequency = nodes.new("ShaderNodeMath")
    layer_frequency.operation = "MULTIPLY"
    layer_frequency.inputs[1].default_value = 24.0
    layer_pattern = nodes.new("ShaderNodeMath")
    layer_pattern.operation = "PINGPONG"
    layer_pattern.inputs[1].default_value = 0.5
    links.new(layer_coordinates.outputs["Z"], layer_frequency.inputs[0])
    layer_ramp = nodes.new("ShaderNodeValToRGB")
    layer_ramp.color_ramp.elements[0].color = (0.68, 0.68, 0.68, 1.0)
    layer_ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    layer_ramp.color_ramp.elements.new(0.07).color = (1.0, 1.0, 1.0, 1.0)
    layer_ramp.color_ramp.elements.new(0.43).color = (1.0, 1.0, 1.0, 1.0)
    layer_ramp.color_ramp.elements.new(0.50).color = (0.68, 0.68, 0.68, 1.0)
    layer_ramp.color_ramp.interpolation = "EASE"
    layer_mix = nodes.new("ShaderNodeMixRGB")
    layer_mix.blend_type = "MULTIPLY"
    layer_mix.inputs["Fac"].default_value = 0.45

    micro_noise = nodes.new("ShaderNodeTexNoise")
    micro_noise.noise_dimensions = "4D"
    micro_noise.inputs["Scale"].default_value = 72.0
    micro_noise.inputs["Detail"].default_value = 2.0
    micro_noise.inputs["Roughness"].default_value = 0.72
    links.new(object_info.outputs["Random"], micro_noise.inputs["W"])
    micro_bump = nodes.new("ShaderNodeBump")
    micro_bump.inputs["Strength"].default_value = 0.15
    micro_bump.inputs["Distance"].default_value = 0.00008
    layer_bump = nodes.new("ShaderNodeBump")
    layer_bump.inputs["Strength"].default_value = 0.22
    layer_bump.inputs["Distance"].default_value = 0.00024
    layer_warp = nodes.new("ShaderNodeMath")
    layer_warp.operation = "SUBTRACT"
    layer_warp.inputs[1].default_value = 0.5
    layer_warp_amount = nodes.new("ShaderNodeMath")
    layer_warp_amount.operation = "MULTIPLY"
    layer_warp_amount.inputs[1].default_value = 0.06
    layer_frequency_warped = nodes.new("ShaderNodeMath")
    layer_frequency_warped.operation = "ADD"
    roughness_variation = nodes.new("ShaderNodeMath")
    roughness_variation.operation = "MULTIPLY_ADD"
    roughness_variation.inputs[1].default_value = 0.06
    roughness_variation.inputs[2].default_value = 0.88

    links.new(coordinates.outputs["Generated"], noise.inputs["Vector"])
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(noise.outputs["Fac"], layer_warp.inputs[0])
    links.new(layer_warp.outputs[0], layer_warp_amount.inputs[0])
    links.new(layer_frequency.outputs[0], layer_frequency_warped.inputs[0])
    links.new(layer_warp_amount.outputs[0], layer_frequency_warped.inputs[1])
    links.new(layer_frequency_warped.outputs[0], layer_pattern.inputs[0])
    links.new(layer_pattern.outputs[0], layer_ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], layer_mix.inputs["Color1"])
    links.new(layer_ramp.outputs["Color"], layer_mix.inputs["Color2"])
    links.new(layer_mix.outputs["Color"], shader.inputs["Base Color"])
    links.new(coordinates.outputs["Generated"], micro_noise.inputs["Vector"])
    links.new(micro_noise.outputs["Fac"], roughness_variation.inputs[0])
    links.new(roughness_variation.outputs[0], shader.inputs["Roughness"])
    links.new(micro_noise.outputs["Fac"], micro_bump.inputs["Height"])
    links.new(layer_pattern.outputs[0], layer_bump.inputs["Height"])
    links.new(micro_bump.outputs["Normal"], layer_bump.inputs["Normal"])
    links.new(layer_bump.outputs["Normal"], shader.inputs["Normal"])


def add_cube(name, location, dimensions, material, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = dimensions
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(material)
    if bevel:
        modifier = obj.modifiers.new("soft_edges", "BEVEL")
        modifier.width = bevel
        modifier.segments = 2
        obj.modifiers.new("weighted_normals", "WEIGHTED_NORMAL")
    return obj


def add_tetrahedron(name, location, edge, material):
    radius = edge / math.sqrt(3.0)
    height = edge * math.sqrt(2.0 / 3.0)
    bpy.ops.mesh.primitive_cone_add(
        vertices=3,
        radius1=radius,
        radius2=0.0,
        depth=height,
        location=location,
    )
    obj = bpy.context.object
    obj.name = name
    obj.data.materials.append(material)
    return obj


def add_safety_ramp(name, y, material):
    half_length = 0.33
    inside_y = y - math.copysign(0.18, y)
    outside_y = inside_y - math.copysign(0.03, y)
    height = 0.03
    vertices = [
        (-half_length, outside_y, 0.0),
        (half_length, outside_y, 0.0),
        (-half_length, inside_y, 0.0),
        (half_length, inside_y, 0.0),
        (-half_length, inside_y, height),
        (half_length, inside_y, height),
    ]
    faces = [(0, 1, 3, 2), (0, 2, 4), (1, 5, 3), (0, 1, 5, 4), (2, 3, 5, 4)]
    mesh = bpy.data.meshes.new(f"{name}_mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def add_safety_rails(label, y, material):
    rail_height = 0.018
    rail_width = 0.012
    floor_z = 0.012
    for x_sign in (-1, 1):
        add_cube(
            f"safe_{label}_side_rail_{'left' if x_sign < 0 else 'right'}",
            (x_sign * 0.324, y, floor_z + rail_height / 2),
            (rail_width, 0.36, rail_height),
            material,
            0.002,
        )
    outer_y = y + math.copysign(0.174, y)
    add_cube(
        f"safe_{label}_outer_rail",
        (0, outer_y, floor_z + rail_height / 2),
        (0.66, rail_width, rail_height),
        material,
        0.002,
    )


def add_start_zone(x_sign, y_sign, floor_z, magenta, gray):
    center_x = x_sign * 1.35
    center_y = y_sign * 1.35
    add_cube(
        f"start_{'NE' if x_sign > 0 and y_sign > 0 else 'NW' if x_sign < 0 and y_sign > 0 else 'SE' if x_sign > 0 else 'SW'}",
        (center_x, center_y, floor_z + 0.001),
        (0.30, 0.30, 0.002),
        magenta,
    )

    # Place three bumps along each inward approach, with 30 mm clearance
    # from the start-zone edge and 50 mm clear gaps between bumps.
    for index in range(3):
        offset = 0.21 + index * 0.11
        add_cube(
            f"speed_bump_x_{x_sign}_{y_sign}_{index}",
            (center_x - x_sign * offset, center_y, floor_z + 0.005),
            (0.06, 0.30, 0.01),
            gray,
        )
        add_cube(
            f"speed_bump_y_{x_sign}_{y_sign}_{index}",
            (center_x, center_y - y_sign * offset, floor_z + 0.005),
            (0.30, 0.06, 0.01),
            gray,
        )


def build_scene(include_safety_class=False):
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for datablocks in (bpy.data.meshes, bpy.data.curves, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for datablock in list(datablocks):
            if datablock.users == 0:
                datablocks.remove(datablock)

    scene = bpy.context.scene
    engine_ids = {item.identifier for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
    if "BLENDER_EEVEE_NEXT" in engine_ids:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    else:
        scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = IMAGE_WIDTH
    scene.render.resolution_y = IMAGE_HEIGHT
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "JPEG"
    scene.render.image_settings.quality = 95
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = -0.35
    scene.view_settings.gamma = 1.0
    scene.render.image_settings.color_mode = "RGB"
    scene.camera = None

    world = bpy.data.worlds.new("rescue_world") if not bpy.data.worlds else bpy.data.worlds[0]
    scene.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.30, 0.31, 0.33, 1.0)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.16

    floor_mat = make_material("arena_floor", (0.27, 0.28, 0.275, 1.0), 1.0)
    add_floor_texture(floor_mat)
    wall_mat = make_material("arena_wall", (0.58, 0.59, 0.57, 1.0), 0.94)
    magenta = make_material("start_magenta", (0.55, 0.012, 0.29, 1.0))
    red = make_material("safe_red", (0.62, 0.012, 0.018, 1.0))
    blue = make_material("safe_blue", (0.012, 0.20, 0.68, 1.0))
    purple = make_material("safe_purple", (0.22, 0.018, 0.45, 1.0))
    dark = make_material("divider_dark", (0.09, 0.08, 0.11, 1.0))
    bump_mat = make_material("bump_gray", (0.68, 0.69, 0.67, 1.0), 0.94)

    table_mat = make_material("table_backdrop", (0.42, 0.43, 0.42, 1.0), 0.92)
    add_cube("table_backdrop", (0, 0, -0.04), (3.8, 3.8, 0.02), table_mat)
    add_cube("arena_floor", (0, 0, -0.012), (3.0, 3.0, 0.024), floor_mat)
    wall_height = 0.075
    add_cube("wall_north", (0, 1.4925, wall_height / 2), (3.0, 0.015, wall_height), wall_mat)
    add_cube("wall_south", (0, -1.4925, wall_height / 2), (3.0, 0.015, wall_height), wall_mat)
    add_cube("wall_east", (1.4925, 0, wall_height / 2), (0.015, 3.0, wall_height), wall_mat)
    add_cube("wall_west", (-1.4925, 0, wall_height / 2), (0.015, 3.0, wall_height), wall_mat)

    # Safety zones are 660 x 360 mm, split into equal 300 mm bays by a 20 mm divider.
    safe_y = 1.32
    for label, y, first_mat, second_mat in (
        ("north", safe_y, red, red),
        ("south", -safe_y, blue, blue),
    ):
        add_cube(f"safe_{label}_base", (0, y, 0.003), (0.66, 0.36, 0.006), purple)
        add_cube(f"safe_{label}_left", (-0.16, y, 0.009), (0.30, 0.30, 0.006), first_mat)
        add_cube(f"safe_{label}_right", (0.16, y, 0.009), (0.30, 0.30, 0.006), second_mat)
        add_cube(f"safe_{label}_divider", (0, y, 0.022), (0.02, 0.30, 0.02), dark)
        add_safety_rails(label, y, purple)
        add_safety_ramp(f"safe_{label}_ramp", y, purple)

    for x_sign in (-1, 1):
        for y_sign in (-1, 1):
            add_start_zone(x_sign, y_sign, 0.0, magenta, bump_mat)

    target_materials = [
        make_material("target_ordinary_green", CLASS_SPECS[0][5], 0.91),
        make_material("target_core_black", CLASS_SPECS[1][5], 0.94),
        make_material("target_casualty_orange", CLASS_SPECS[2][5], 0.90),
        make_material("target_hazard_blue", CLASS_SPECS[3][5], 0.91),
    ]
    for material in target_materials:
        add_surface_grain(material)
    targets = []
    serial = 0
    for name, class_id, count, shape, size, _color in CLASS_SPECS:
        for _ in range(count):
            serial += 1
            if shape == "tetrahedron":
                obj = add_tetrahedron(f"target_{serial:02d}_{name}", (0, 0, 0.03), size, target_materials[class_id])
            else:
                dimensions = (size, size, size) if shape == "cube" else size
                obj = add_cube(f"target_{serial:02d}_{name}", (0, 0, 0.03), dimensions, target_materials[class_id], 0.0015)
            obj.pass_index = serial
            obj["class_id"] = class_id
            targets.append(obj)

    camera_data = bpy.data.cameras.new("gc2093_camera_data")
    camera = bpy.data.objects.new("gc2093_camera", camera_data)
    scene.collection.objects.link(camera)
    camera.data.lens = 24.0
    camera.data.sensor_width = 36.0
    camera.data.sensor_fit = "HORIZONTAL"
    camera.data.clip_start = 0.05
    camera.data.clip_end = 20.0
    scene.camera = camera

    for name, location, energy, size in (
        ("arena_key_light", (-0.8, -0.6, 2.3), 135.0, 1.2),
        ("arena_fill_light", (0.8, -0.2, 2.0), 55.0, 1.5),
        ("arena_back_light", (0.0, 1.0, 2.4), 40.0, 1.4),
    ):
        light_data = bpy.data.lights.new(f"{name}_data", type="AREA")
        light = bpy.data.objects.new(name, light_data)
        scene.collection.objects.link(light)
        light.location = location
        light.data.energy = energy
        light.data.shape = "DISK"
        light.data.size = size
        light.data.use_shadow = True

    scene.render.image_settings.file_format = "JPEG"
    scene.render.filepath = str(DATASET_PATH / "preview")
    scene["target_class_names"] = CLASS_NAMES
    scene["target_count"] = len(targets)
    scene["include_safety_class"] = include_safety_class
    return targets


def targets_by_class(targets):
    grouped = {class_id: [] for class_id in range(len(CLASS_SPECS))}
    for target in targets:
        class_id = int(target.get("class_id", -1))
        if class_id in grouped:
            grouped[class_id].append(target)
    return grouped


def place_targets(targets, rng, include_safety_class=False, scenario=None):
    occupied = []
    grouped = targets_by_class(targets)
    forced_locations = {}
    focus_target = None

    if scenario == "casualty_red_zone" and grouped[2]:
        focus_target = rng.choice(grouped[2])
        forced_locations[focus_target.name] = (
            rng.choice((-1, 1)) * rng.uniform(0.12, 0.20),
            rng.uniform(1.27, 1.37),
        )
    elif scenario == "hazard_blue_zone" and grouped[3]:
        focus_target = rng.choice(grouped[3])
        forced_locations[focus_target.name] = (
            rng.choice((-1, 1)) * rng.uniform(0.12, 0.20),
            rng.uniform(-1.37, -1.27),
        )
    elif scenario == "hazard_near_ordinary" and grouped[3] and grouped[0]:
        focus_target = rng.choice(grouped[3])
        ordinary_target = rng.choice(grouped[0])
        center_x = rng.uniform(-0.65, 0.65)
        center_y = rng.uniform(-0.65, 0.65)
        forced_locations[focus_target.name] = (center_x - 0.035, center_y)
        forced_locations[ordinary_target.name] = (center_x + 0.035, center_y)
    elif scenario == "core_low_light" and grouped[1]:
        focus_target = rng.choice(grouped[1])
        forced_locations[focus_target.name] = (
            rng.uniform(-0.75, 0.75),
            rng.uniform(-0.75, 0.75),
        )

    pair_scenarios = {
        "ordinary_casualty_pair": (0, 2),
        "ordinary_hazard_pair": (0, 3),
        "casualty_hazard_pair": (2, 3),
        "core_ordinary_pair": (1, 0),
    }
    if scenario in pair_scenarios:
        focus_class, companion_class = pair_scenarios[scenario]
        if grouped[focus_class] and grouped[companion_class]:
            focus_target = rng.choice(grouped[focus_class])
            companion = rng.choice(grouped[companion_class])
            center_x = rng.uniform(-0.70, 0.70)
            center_y = rng.uniform(-0.70, 0.70)
            angle = rng.uniform(0.0, math.tau)
            gap = rng.uniform(0.12, 0.24)
            offset = Vector((math.cos(angle) * gap, math.sin(angle) * gap))
            forced_locations[focus_target.name] = (center_x - offset.x / 2, center_y - offset.y / 2)
            forced_locations[companion.name] = (center_x + offset.x / 2, center_y + offset.y / 2)

    ordered_targets = sorted(targets, key=lambda target: target.name not in forced_locations)
    for target in ordered_targets:
        for attempt in range(300):
            if target.name in forced_locations:
                x, y = forced_locations[target.name]
                in_safety_bay = scenario in {"casualty_red_zone", "hazard_blue_zone"}
            elif include_safety_class and rng.random() < 0.22:
                x = rng.choice((-1, 1)) * rng.uniform(0.055, 0.265)
                y = rng.choice((-1, 1)) * rng.uniform(1.20, 1.43)
                in_safety_bay = True
            else:
                x = rng.uniform(-1.20, 1.20)
                y = rng.uniform(-1.12, 1.12)
                in_safety_bay = False
            if abs(x) < 0.38 and abs(y) > 1.0 and not in_safety_bay:
                continue
            if abs(x) > 1.18 and abs(y) > 1.18:
                continue
            if any((x - ox) ** 2 + (y - oy) ** 2 < 0.105**2 for ox, oy in occupied):
                continue
            occupied.append((x, y))
            target.location = (x, y, 0.025)
            target.rotation_euler = (
                0.0,
                0.0,
                rng.uniform(0.0, math.tau),
            )
            bpy.context.view_layer.update()
            lowest_z = min(
                (target.matrix_world @ Vector(corner)).z
                for corner in target.bound_box
            )
            target.location.z += 0.0005 - lowest_z
            break
    return focus_target


def choose_coverage_focus(targets, class_image_counts, coverage_fractions, sample_count, rng,
                          class_focus_counts=None):
    grouped = targets_by_class(targets)
    deficits = []
    desired_focus_images = max(1, math.ceil(sample_count / len(CLASS_SPECS)))
    for class_id, fraction in enumerate(coverage_fractions):
        desired_images = math.ceil(sample_count * fraction)
        image_deficit = max(0, desired_images - class_image_counts[class_id])
        focus_deficit = 0
        if class_focus_counts is not None:
            focus_deficit = max(0, desired_focus_images - class_focus_counts[class_id])
        deficit = image_deficit + focus_deficit
        if deficit and grouped[class_id]:
            deficits.append((class_id, deficit))

    total_deficit = sum(deficit for _class_id, deficit in deficits)
    if not total_deficit:
        return None

    draw = rng.uniform(0, total_deficit)
    for class_id, deficit in deficits:
        draw -= deficit
        if draw <= 0:
            return rng.choice(grouped[class_id])
    return rng.choice(grouped[deficits[-1][0]])


def choose_hard_case(available_scenarios, scenario_counts, target_scene_images, hard_case_fraction, rng):
    if not available_scenarios or rng.random() >= hard_case_fraction:
        return None
    desired_each = max(1, math.ceil(target_scene_images * hard_case_fraction / len(available_scenarios)))
    deficits = {
        scenario: max(0, desired_each - scenario_counts.get(scenario, 0))
        for scenario in available_scenarios
    }
    highest = max(deficits.values())
    candidates = [scenario for scenario in available_scenarios if deficits[scenario] == highest]
    return rng.choice(candidates)


def set_camera_pose(camera, targets, rng, fov_degrees, estimated_height=0.75, height_spread=0.35,
                    focus_target=None, focus_location=None, closeup=False):
    if focus_target is not None:
        focus = focus_target.location.copy()
    elif focus_location is not None:
        focus = focus_location.copy()
    else:
        focus = rng.choice(targets).location.copy()
    camera_height = max(0.25, rng.gauss(estimated_height, max(0.03, estimated_height * height_spread)))
    distance_range = (0.16, 0.46) if closeup else (0.45, 1.15)
    for _ in range(40):
        distance = rng.uniform(*distance_range)
        yaw = rng.uniform(0.0, math.tau)
        x = focus.x - math.cos(yaw) * distance
        y = focus.y - math.sin(yaw) * distance
        if -1.38 <= x <= 1.38 and -1.38 <= y <= 1.38:
            camera.location = (x, y, camera_height)
            break
    else:
        camera.location = (focus.x - 0.5, focus.y, camera_height)

    direction = focus - camera.location
    base_yaw = math.atan2(direction.y, direction.x)
    yaw = base_yaw + math.radians(rng.uniform(-15.0, 15.0))
    downward = math.atan2(camera_height - focus.z, max(0.05, math.hypot(direction.x, direction.y)))
    pitch = min(math.radians(78.0), max(math.radians(24.0), downward + math.radians(rng.uniform(-9.0, 9.0))))
    direction = Vector((math.cos(yaw) * math.cos(pitch), math.sin(yaw) * math.cos(pitch), -math.sin(pitch)))
    camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    camera.data.angle_x = math.radians(fov_degrees + rng.uniform(-4.0, 4.0))


def set_lighting(scene, rng, light_strength=0.8, scenario=None, exposure=-0.25,
                 variation_percent=20.0):
    lights = (
        ("arena_key_light", 90.0, 160.0),
        ("arena_fill_light", 30.0, 70.0),
        ("arena_back_light", 20.0, 55.0),
    )
    for name, low_energy, high_energy in lights:
        light = bpy.data.objects[name]
        light.location = (
            rng.uniform(-1.15, 1.15),
            rng.uniform(-1.15, 1.15),
            rng.uniform(2.0, 2.8),
        )
        scenario_scale = 0.58 if scenario == "core_low_light" else 1.0
        light.data.energy = rng.uniform(low_energy, high_energy) * light_strength * scenario_scale
        light.data.size = rng.uniform(1.0, 1.8)
        target = Vector((0.0, 0.0, 0.0))
        light.rotation_euler = (target - light.location).to_track_quat("-Z", "Y").to_euler()
        temperature_shift = rng.uniform(-0.025, 0.025)
        light.data.color = (1.0, 1.0 + temperature_shift, 1.0 - temperature_shift)
    ambient_scale = 0.58 if scenario == "core_low_light" else 1.0
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = rng.uniform(0.24, 0.38) * ambient_scale
    variation_scale = min(1.0, max(0.0, variation_percent) / 20.0)
    scene.view_settings.exposure = exposure + rng.uniform(-0.35, 0.35) * variation_scale
    if scenario == "core_low_light":
        scene.view_settings.exposure -= 0.15


def projected_bbox(scene, camera, obj):
    bpy.context.view_layer.update()
    local_vertices = [vertex.co.copy() for vertex in obj.data.vertices]
    world_vertices = [obj.matrix_world @ vertex for vertex in local_vertices]
    camera_inverse = camera.matrix_world.inverted()
    camera_points = [camera_inverse @ point for point in world_vertices]
    near_clip = camera.data.clip_start
    visible_points = [
        point for point, camera_point in zip(world_vertices, camera_points)
        if -camera_point.z >= near_clip
    ]

    # Clip real mesh edges at the near plane. Object bounding boxes invent
    # corners for tetrahedra, which made their training boxes much too loose.
    for edge in obj.data.edges:
        first_index, second_index = edge.vertices
        first_depth = -camera_points[first_index].z
        second_depth = -camera_points[second_index].z
        if (first_depth < near_clip) == (second_depth < near_clip):
            continue
        amount = (near_clip - first_depth) / (second_depth - first_depth)
        visible_points.append(world_vertices[first_index].lerp(world_vertices[second_index], amount))

    if not visible_points:
        return None
    projected = [bpy_extras.object_utils.world_to_camera_view(scene, camera, point) for point in visible_points]
    x0 = max(0.0, min(point.x for point in projected))
    x1 = min(1.0, max(point.x for point in projected))
    y0 = max(0.0, min(point.y for point in projected))
    y1 = min(1.0, max(point.y for point in projected))
    if x1 <= x0 or y1 <= y0:
        return None
    return ((x0 + x1) / 2, 1 - (y0 + y1) / 2, x1 - x0, y1 - y0)


def projected_safety_bbox(scene, camera, label, min_visible_fraction=0.35, samples_per_axis=12):
    """Box only camera-visible pixels that hit the colored safety-zone pads."""
    bpy.context.view_layer.update()
    pad_names = (f"safe_{label}_left", f"safe_{label}_right")
    pad_objects = [bpy.data.objects.get(name) for name in pad_names]
    pad_objects = [obj for obj in pad_objects if obj is not None]
    if not pad_objects:
        return None

    polygons = []
    total_samples = 0
    for pad in pad_objects:
        top_z = max(vertex.co.z for vertex in pad.data.vertices)
        top_vertices = [vertex for vertex in pad.data.vertices if abs(vertex.co.z - top_z) < 1e-7]
        if len(top_vertices) < 4:
            continue
        corners = sorted(
            (pad.matrix_world @ vertex.co for vertex in top_vertices),
            key=lambda point: math.atan2(point.y - pad.location.y, point.x - pad.location.x),
        )
        projected = [bpy_extras.object_utils.world_to_camera_view(scene, camera, point)
                     for point in corners]
        if any(point.z <= 0 for point in projected):
            continue
        polygon = [(point.x, point.y) for point in projected]
        x0 = min(point[0] for point in polygon)
        x1 = max(point[0] for point in polygon)
        y0 = min(point[1] for point in polygon)
        y1 = max(point[1] for point in polygon)
        if x1 <= 0 or x0 >= 1 or y1 <= 0 or y0 >= 1:
            continue
        polygons.append((pad.name, polygon, x0, x1, y0, y1))

    if not polygons:
        return None

    frame = camera.data.view_frame(scene=scene)
    frame_x0 = min(point.x for point in frame)
    frame_x1 = max(point.x for point in frame)
    frame_y0 = min(point.y for point in frame)
    frame_y1 = max(point.y for point in frame)
    frame_z = sum(point.z for point in frame) / len(frame)
    camera_origin = camera.matrix_world.translation
    depsgraph = bpy.context.evaluated_depsgraph_get()
    visible = []

    for _name, polygon, x0, x1, y0, y1 in polygons:
        for row in range(samples_per_axis):
            y = y0 + (row + 0.5) * (y1 - y0) / samples_per_axis
            for column in range(samples_per_axis):
                x = x0 + (column + 0.5) * (x1 - x0) / samples_per_axis
                inside = False
                previous = polygon[-1]
                for current in polygon:
                    if ((current[1] > y) != (previous[1] > y)
                            and x < (previous[0] - current[0]) * (y - current[1])
                            / (previous[1] - current[1]) + current[0]):
                        inside = not inside
                    previous = current
                if not inside:
                    continue
                total_samples += 1
                if not 0 <= x <= 1 or not 0 <= y <= 1:
                    continue
                local_ray = Vector((
                    frame_x0 + x * (frame_x1 - frame_x0),
                    frame_y0 + y * (frame_y1 - frame_y0),
                    frame_z,
                ))
                direction = (camera.matrix_world.to_3x3() @ local_ray).normalized()
                hit, location, _normal, _face, hit_object, _matrix = scene.ray_cast(
                    depsgraph, camera_origin, direction, distance=camera.data.clip_end
                )
                if hit and hit_object.name in pad_names:
                    projected_hit = bpy_extras.object_utils.world_to_camera_view(scene, camera, location)
                    visible.append((projected_hit.x, projected_hit.y))

    if not visible or len(visible) / max(1, total_samples) < min_visible_fraction:
        return None
    x0 = min(point[0] for point in visible)
    x1 = max(point[0] for point in visible)
    y0 = min(point[1] for point in visible)
    y1 = max(point[1] for point in visible)
    if x1 <= x0 or y1 <= y0:
        return None
    return ((x0 + x1) / 2, 1 - (y0 + y1) / 2, x1 - x0, y1 - y0)


def projected_labels(scene, targets, include_safety_class=False, class_names=None):
    class_names = class_names or CLASS_NAMES
    labels = []
    for target in targets:
        bbox = projected_bbox(scene, scene.camera, target)
        if bbox:
            labels.append((target["class_id"], *bbox))
    if include_safety_class:
        for obj in scene.objects:
            if obj.name.startswith("safe_") and obj.name.endswith("_base"):
                label = "north" if "north" in obj.name else "south"
                bbox = projected_safety_bbox(scene, scene.camera, label)
                if bbox:
                    safety_class_id = len(CLASS_SPECS) + (0 if label == "north" else 1)
                    labels.append((safety_class_id, *bbox))
    return labels


def write_dataset_yaml(output_dir, class_names):
    names = ", ".join(f"{index}: {name}" for index, name in enumerate(class_names))
    content = (
        "# YOLOv5 dataset configuration\n"
        f"path: {json.dumps(str(output_dir.resolve()))}\n"
        "train: images/train\n"
        "val: images/val\n"
        "test: images/test\n"
        f"nc: {len(class_names)}\n"
        f"names: {json.dumps(class_names, ensure_ascii=False)}\n"
    )
    (output_dir / "data.yaml").write_text(content, encoding="utf-8")
    (output_dir / "classes.txt").write_text(names + "\n", encoding="utf-8")


def write_json_atomic(path, value):
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary_path.replace(path)


def source_revision():
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
            capture_output=True, text=True, timeout=3,
        )
        revision = result.stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, check=True,
            capture_output=True, text=True, timeout=3,
        )
        dirty = bool(status.stdout.strip())
        return {"git_revision": revision, "working_tree_dirty": dirty}
    except (OSError, subprocess.SubprocessError):
        return {"git_revision": None, "working_tree_dirty": None}


def dataset_inventory(output_dir, class_names):
    split_images = {}
    split_label_files = {}
    class_instances = [0] * len(class_names)
    for split in ("train", "val", "test"):
        image_dir = output_dir / "images" / split
        label_dir = output_dir / "labels" / split
        split_images[split] = sum(1 for path in image_dir.iterdir() if path.is_file()) if image_dir.is_dir() else 0
        label_files = list(label_dir.glob("*.txt")) if label_dir.is_dir() else []
        split_label_files[split] = len(label_files)
        for label_path in label_files:
            for line in label_path.read_text(encoding="utf-8").splitlines():
                fields = line.split()
                if fields:
                    class_id = int(fields[0])
                    if 0 <= class_id < len(class_instances):
                        class_instances[class_id] += 1
    return {
        "images_by_split": split_images,
        "label_files_by_split": split_label_files,
        "instances_by_class": {
            name: class_instances[class_id] for class_id, name in enumerate(class_names)
        },
    }


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=200, help="number of rendered images")
    parser.add_argument("--seed", type=int, default=27, help="base random seed")
    parser.add_argument("--fov", type=float, default=70.0, help="horizontal camera field of view in degrees")
    parser.add_argument("--output", type=Path, default=DATASET_PATH, help="YOLO dataset output directory")
    parser.add_argument("--build-only", action="store_true", help="save the scene without rendering images")
    parser.add_argument("--preview-only", action="store_true", help="render one labeled preview without creating a dataset")
    parser.add_argument("--reuse-scene", action="store_true", help="render from the currently opened .blend")
    parser.add_argument("--overwrite", action="store_true", help="rerender images that already exist")
    parser.add_argument("--samples-per-pixel", type=int, default=64, help="render samples")
    parser.add_argument("--config", type=Path, help="JSON file with renderer, resolution, camera and class options")
    if "--" in sys.argv:
        argv = sys.argv[sys.argv.index("--") + 1 :]
    else:
        argv = []
    args = parser.parse_args(argv)
    args.config = json.loads(args.config.read_text(encoding="utf-8")) if args.config else {}
    return args


def render_dataset(args, targets, preview_only=False):
    config = args.config
    apply_target_colors(config)
    class_names = list(config.get("class_names", CLASS_NAMES))
    if config.get("include_safety_class"):
        safety_names = config.get("safety_class_names", SAFETY_CLASS_NAMES)
        class_names.extend(safety_names)
    output_dir = args.output.resolve()
    if preview_only:
        output_dir.mkdir(parents=True, exist_ok=True)
    else:
        for split in ("train", "val", "test"):
            (output_dir / "images" / split).mkdir(parents=True, exist_ok=True)
            (output_dir / "labels" / split).mkdir(parents=True, exist_ok=True)
        write_dataset_yaml(output_dir, class_names)

    scene = bpy.context.scene
    scene.render.resolution_x = int(config.get("width", IMAGE_WIDTH))
    scene.render.resolution_y = int(config.get("height", IMAGE_HEIGHT))
    scene.render.resolution_percentage = 100
    image_format = config.get("image_format", "JPEG").upper()
    scene.render.image_settings.file_format = image_format
    scene.render.image_settings.quality = int(config.get("jpeg_quality", 95))
    scene.render.image_settings.color_mode = "RGB"
    requested_engine = config.get("renderer", "EEVEE").upper()
    if requested_engine == "CYCLES":
        try:
            bpy.ops.preferences.addon_enable(module="cycles")
        except Exception:
            pass
    cycles_available = bool(getattr(bpy.app.build_options, "cycles", False))
    engine_ids = {
        item.identifier
        for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items
    }
    if requested_engine == "CYCLES" and cycles_available:
        scene.render.engine = "CYCLES"
        scene.cycles.device = "CPU"
        scene.cycles.samples = max(1, args.samples_per_pixel)
        scene.cycles.use_denoising = True
    else:
        scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engine_ids else "BLENDER_EEVEE"
        scene.eevee.taa_render_samples = max(1, args.samples_per_pixel)
        if requested_engine == "CYCLES":
            print("Cycles 不可用，已自动切换到 EEVEE", flush=True)
    effective_engine = scene.render.engine
    scene.view_settings.exposure = float(config.get("exposure", -0.25))
    scene.render.threads_mode = "FIXED"
    scene.render.threads = max(1, os.cpu_count() or 1)
    scene.render.use_file_extension = True

    camera = scene.camera
    sample_count = 1 if preview_only else args.samples
    project_name = str(config.get("project_name", output_dir.name))
    run_started_at = dt.datetime.now(dt.timezone.utc).isoformat()
    metadata_path = output_dir / "run_metadata.json"
    project_slug = "".join(character for character in project_name if character.isalnum() or character in "-_.")
    project_slug = project_slug.strip("._") or "rescue"
    core_closeup_fraction = float(config.get("core_closeup_fraction", 0.4))
    target_free_fraction = float(config.get("target_free_fraction", 0.1))
    coverage_fractions = [float(value) for value in config.get("class_coverage_fraction", [0.55, 0.55, 0.55, 0.70])]
    hard_case_fraction = float(config.get("hard_case_fraction", 0.25))
    hard_case_scenarios = list(config.get("hard_case_scenarios", []))
    valid_scenarios = {
        "casualty_red_zone", "hazard_blue_zone", "hazard_near_ordinary", "core_low_light",
        "ordinary_casualty_pair", "ordinary_hazard_pair", "casualty_hazard_pair",
        "core_ordinary_pair",
    }
    if (len(coverage_fractions) != len(CLASS_SPECS)
            or any(not 0.0 <= value <= 1.0 for value in coverage_fractions)
            or not 0.0 <= hard_case_fraction <= 0.6
            or any(scenario not in valid_scenarios for scenario in hard_case_scenarios)):
        raise SystemExit("Invalid class coverage or hard-case sampling settings")
    if not 0.0 <= core_closeup_fraction <= 1.0 or not 0.0 <= target_free_fraction <= 1.0:
        raise SystemExit("core_closeup_fraction and target_free_fraction must be between 0 and 1")
    grouped_targets = targets_by_class(targets)
    scenario_requirements = {
        "casualty_red_zone": (2,),
        "hazard_blue_zone": (3,),
        "hazard_near_ordinary": (0, 3),
        "core_low_light": (1,),
        "ordinary_casualty_pair": (0, 2),
        "ordinary_hazard_pair": (0, 3),
        "casualty_hazard_pair": (2, 3),
        "core_ordinary_pair": (0, 1),
    }
    available_scenarios = [
        scenario for scenario in hard_case_scenarios
        if all(grouped_targets[class_id] for class_id in scenario_requirements[scenario])
    ]
    target_image_budget = 1 if preview_only else max(1, math.ceil(sample_count * (1.0 - target_free_fraction)))
    class_image_counts = [0] * len(class_names)
    class_instance_counts = [0] * len(class_names)
    class_focus_counts = [0] * len(CLASS_SPECS)
    class_closeup_counts = [0] * len(CLASS_SPECS)
    class_box_sizes = [[] for _ in class_names]
    class_scale_counts = [{"small": 0, "medium": 0, "large": 0} for _ in class_names]
    combination_counts = {}
    split_counts = {"train": 0, "val": 0}
    empty_label_images = 0
    empty_label_images_by_split = {"train": 0, "val": 0}
    scenario_counts = {scenario: 0 for scenario in available_scenarios}
    rendered_count = 0
    skipped_count = 0
    target_scene_images = 0

    generator_path = Path(__file__).resolve()
    try:
        generator_sha256 = hashlib.sha256(generator_path.read_bytes()).hexdigest()
    except OSError:
        generator_sha256 = None
    revision = source_revision()
    effective_config = {
        **config,
        "samples": sample_count,
        "seed": args.seed,
        "fov": args.fov,
        "samples_per_pixel": args.samples_per_pixel,
        "output_dir": str(output_dir),
        "overwrite": args.overwrite,
        "reuse_scene": args.reuse_scene,
    }
    run_metadata = {
        "status": "running",
        "project": project_name,
        "started_at_utc": run_started_at,
        "requested_images": sample_count,
        "requested_renderer": requested_engine,
        "effective_renderer": effective_engine,
        "blender_version": bpy.app.version_string,
        "generator": {
            "file": generator_path.name,
            "sha256": generator_sha256,
            **revision,
        },
        "configuration": effective_config,
        "output_inventory_before_run": dataset_inventory(output_dir, class_names),
    }
    if not preview_only:
        write_json_atomic(metadata_path, run_metadata)

    for index in range(sample_count):
        seed_material = f"{args.seed}:{project_name}:{index}".encode("utf-8")
        sample_seed = int.from_bytes(hashlib.blake2b(seed_material, digest_size=8).digest(), "big")
        rng = random.Random(sample_seed)
        suffix = ".png" if image_format == "PNG" else ".jpg"
        if preview_only:
            split = "preview"
            image_path = output_dir / f"preview{suffix}"
            label_path = output_dir / "preview.txt"
        else:
            # Keep adjacent samples from the same deterministic batch together.
            split = "val" if (index // 10) % 5 == 0 else "train"
            filename = f"{project_slug}_{index + 1:06d}"
            image_path = output_dir / "images" / split / f"{filename}{suffix}"
            label_path = output_dir / "labels" / split / f"{filename}.txt"
            if image_path.exists() and label_path.exists() and not args.overwrite:
                skipped_count += 1
                continue

        target_free = not preview_only and rng.random() < target_free_fraction
        scenario = None
        if not target_free and available_scenarios:
            scenario = choose_hard_case(
                available_scenarios, scenario_counts, target_scene_images,
                hard_case_fraction, rng,
            )
        if scenario is not None:
            scenario_counts[scenario] += 1
        scenario_focus = place_targets(targets, rng, config.get("include_safety_class", False), scenario)
        set_target_color_noise(targets, config, rng)
        if target_free:
            for target in targets:
                target.hide_render = True
            focus_location = Vector((rng.uniform(-1.0, 1.0), rng.uniform(-1.0, 1.0), 0.0))
        else:
            for target in targets:
                target.hide_render = False
            focus_location = None
        if target_free:
            focus_target = None
            core_closeup = False
        elif scenario is not None:
            focus_target = scenario_focus
            core_closeup = scenario in {"core_low_light"} or rng.random() < core_closeup_fraction
        else:
            focus_target = choose_coverage_focus(targets, class_image_counts, coverage_fractions,
                                                 target_image_budget, rng,
                                                 class_focus_counts)
            if focus_target is None:
                focus_target = rng.choice(targets) if targets else None
            focus_class = int(focus_target.get("class_id", -1)) if focus_target else -1
            if 0 <= focus_class < len(CLASS_SPECS):
                class_focus_counts[focus_class] += 1
                closeup_ratio = class_closeup_counts[focus_class] / class_focus_counts[focus_class]
                core_closeup = closeup_ratio < core_closeup_fraction or rng.random() < core_closeup_fraction * 0.35
            else:
                core_closeup = rng.random() < core_closeup_fraction
        if scenario is not None and focus_target is not None:
            focus_class = int(focus_target.get("class_id", -1))
            if 0 <= focus_class < len(CLASS_SPECS):
                class_focus_counts[focus_class] += 1
        set_camera_pose(camera, targets, rng, args.fov,
                        float(config.get("camera_height", 0.75)),
                        float(config.get("height_spread", 0.35)),
                        focus_target=focus_target,
                        focus_location=focus_location,
                        closeup=core_closeup)
        set_lighting(
            scene, rng, float(config.get("light_strength", 0.8)), scenario,
            float(config.get("exposure", -0.25)),
            float(config.get("light_variation_percent", 20.0)),
        )
        scene.render.filepath = str(image_path.with_suffix(""))
        try:
            bpy.ops.render.render(write_still=True)
        finally:
            for target in targets:
                target.hide_render = False
        visible_targets = [] if target_free else targets
        labels = projected_labels(scene, visible_targets, config.get("include_safety_class", False), class_names)
        rendered_count += 1
        if not target_free:
            target_scene_images += 1
        if not target_free and core_closeup and focus_target is not None:
            focus_class = int(focus_target.get("class_id", -1))
            if 0 <= focus_class < len(CLASS_SPECS):
                class_closeup_counts[focus_class] += 1
        image_classes = set()
        for class_id, _x, _y, box_width, box_height in labels:
            image_classes.add(class_id)
            class_instance_counts[class_id] += 1
            scale = min(320 / scene.render.resolution_x, 320 / scene.render.resolution_y)
            box_width_320 = box_width * scene.render.resolution_x * scale
            box_height_320 = box_height * scene.render.resolution_y * scale
            class_box_sizes[class_id].append((box_width_320, box_height_320))
            longest_side = max(box_width_320, box_height_320)
            bucket = "small" if longest_side < 32 else ("medium" if longest_side < 96 else "large")
            class_scale_counts[class_id][bucket] += 1
        for class_id in image_classes:
            class_image_counts[class_id] += 1
        if not labels:
            empty_label_images += 1
            empty_label_images_by_split[split] = empty_label_images_by_split.get(split, 0) + 1
        for first_index, first_class in enumerate(sorted(image_classes)):
            for second_class in sorted(image_classes)[first_index + 1:]:
                key = f"{class_names[first_class]} + {class_names[second_class]}"
                combination_counts[key] = combination_counts.get(key, 0) + 1
        split_counts[split] = split_counts.get(split, 0) + 1
        label_path.write_text(
            "".join(f"{class_id} {x:.6f} {y:.6f} {width:.6f} {height:.6f}\n" for class_id, x, y, width, height in labels),
            encoding="utf-8",
        )
        sample_kind = "target-free" if target_free else (scenario or ("core close-up" if core_closeup else "full scene"))
        print(f"[{index + 1}/{sample_count}] {split}/{image_path.name}: {len(labels)} labels ({sample_kind})")

    if not preview_only:
        classes_report = []
        for class_id, class_name in enumerate(class_names):
            sizes = class_box_sizes[class_id]
            classes_report.append({
                "class_id": class_id,
                "name": class_name,
                "target_image_coverage": coverage_fractions[class_id] if class_id < len(CLASS_SPECS) else None,
                "visible_images": class_image_counts[class_id],
                "actual_coverage": round(
                    class_image_counts[class_id]
                    / max(1, target_scene_images if class_id < len(CLASS_SPECS) else rendered_count),
                    4,
                ),
                "instances": class_instance_counts[class_id],
                "box_size_320px": {
                    "count": len(sizes),
                    "width_min": round(min((size[0] for size in sizes), default=0), 2),
                    "width_median": round(sorted(size[0] for size in sizes)[len(sizes) // 2], 2) if sizes else 0,
                    "height_min": round(min((size[1] for size in sizes), default=0), 2),
                    "height_median": round(sorted(size[1] for size in sizes)[len(sizes) // 2], 2) if sizes else 0,
                },
                "scale_buckets_320px": class_scale_counts[class_id],
                "focused_images": class_focus_counts[class_id] if class_id < len(CLASS_SPECS) else None,
                "focused_closeups": class_closeup_counts[class_id] if class_id < len(CLASS_SPECS) else None,
            })
        report = {
            "project": project_name,
            "seed": args.seed,
            "requested_images": sample_count,
            "rendered_images": rendered_count,
            "skipped_existing_images": skipped_count,
            "target_scene_images": target_scene_images,
            "empty_label_images": empty_label_images,
            "empty_label_images_by_split": empty_label_images_by_split,
            "coverage_denominator": {
                "physical_targets": "rendered images with targets placed",
                "safety_zones": "all rendered images",
            },
            "classes": classes_report,
            "hard_case_fraction": hard_case_fraction,
            "hard_case_scenarios_selected": scenario_counts,
            "combination_images": combination_counts,
            "split_images": split_counts,
            "box_dimensions_reference": "320px letterboxed input; widths and heights are approximate pixel extents",
        }
        write_json_atomic(output_dir / "sampling_report.json", report)
        run_metadata.update({
            "status": "completed",
            "completed_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "rendered_images_this_run": rendered_count,
            "skipped_existing_images_this_run": skipped_count,
            "sampling_report": "sampling_report.json",
            "output_inventory_after_run": dataset_inventory(output_dir, class_names),
        })
        write_json_atomic(metadata_path, run_metadata)
        print("Run metadata:", metadata_path, flush=True)
        print("Sampling report:", output_dir / "sampling_report.json", flush=True)


def main():
    args = parse_args()
    args.output = args.output.expanduser()
    if args.samples < 1:
        raise SystemExit("--samples must be at least 1")
    if not 20.0 <= args.fov <= 140.0:
        raise SystemExit("--fov must be between 20 and 140 degrees")
    config = args.config
    supplied_names = config.get("class_names", CLASS_NAMES)
    if len(supplied_names) != len(CLASS_SPECS) or any(not name.strip() for name in supplied_names):
        raise SystemExit("class_names must contain four non-empty names")
    safety_names = config.get("safety_class_names", SAFETY_CLASS_NAMES)
    if config.get("include_safety_class") and (
        len(safety_names) != 2 or any(not name.strip() for name in safety_names)
    ):
        raise SystemExit("safety_class_names must contain red and blue names")

    if args.reuse_scene:
        targets = [obj for obj in bpy.context.scene.objects if obj.name.startswith("target_")]
        if not targets:
            raise SystemExit("No target objects found in the opened scene")
        if not args.preview_only:
            args.output.mkdir(parents=True, exist_ok=True)
            source_scene = Path(bpy.data.filepath).resolve()
            archived_scene = args.output / "rescue_arena.blend"
            if source_scene.is_file() and source_scene != archived_scene.resolve():
                shutil.copy2(source_scene, archived_scene)
    else:
        targets = build_scene(config.get("include_safety_class", False))
        if not args.preview_only:
            args.output.mkdir(parents=True, exist_ok=True)
            scene_path = args.output / "rescue_arena.blend"
            bpy.ops.wm.save_as_mainfile(filepath=str(scene_path))
            print(f"Saved Blender scene: {scene_path}")

    if not args.build_only:
        render_dataset(args, targets, args.preview_only)
    print("Dataset generation complete")


if __name__ == "__main__":
    main()
