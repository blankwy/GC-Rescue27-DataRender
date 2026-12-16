"""Build the 2027 rescue arena and render a YOLOv5 detection dataset."""

import argparse
import hashlib
import json
import math
import os
import random
import shutil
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
            elif node.type == "VALTORGB":
                node.color_ramp.elements[0].color = tuple(channel * 0.94 for channel in rgba[:3]) + (rgba[3],)
                node.color_ramp.elements[1].color = tuple(channel * 1.03 for channel in rgba[:3]) + (rgba[3],)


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
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 32.0
    noise.inputs["Detail"].default_value = 2.0
    ramp = nodes.new("ShaderNodeValToRGB")
    base_color = tuple(shader.inputs["Base Color"].default_value)
    ramp.color_ramp.elements[0].color = tuple(channel * 0.94 for channel in base_color[:3]) + (base_color[3],)
    ramp.color_ramp.elements[1].color = tuple(channel * 1.03 for channel in base_color[:3]) + (base_color[3],)
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.08
    bump.inputs["Distance"].default_value = 0.00012
    links.new(coordinates.outputs["Generated"], noise.inputs["Vector"])
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], shader.inputs["Base Color"])
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], shader.inputs["Normal"])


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


def place_targets(targets, rng, include_safety_class=False):
    occupied = []
    for target in targets:
        for attempt in range(300):
            if include_safety_class and rng.random() < 0.22:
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


def set_lighting(scene, rng, light_strength=0.8):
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
        light.data.energy = rng.uniform(low_energy, high_energy) * light_strength
        light.data.size = rng.uniform(1.0, 1.8)
        target = Vector((0.0, 0.0, 0.0))
        light.rotation_euler = (target - light.location).to_track_quat("-Z", "Y").to_euler()
        temperature_shift = rng.uniform(-0.025, 0.025)
        light.data.color = (1.0, 1.0 + temperature_shift, 1.0 - temperature_shift)
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = rng.uniform(0.24, 0.38)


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
    scene.view_settings.exposure = float(config.get("exposure", -0.25))
    scene.render.threads_mode = "FIXED"
    scene.render.threads = max(1, os.cpu_count() or 1)
    scene.render.use_file_extension = True

    camera = scene.camera
    sample_count = 1 if preview_only else args.samples
    project_name = str(config.get("project_name", output_dir.name))
    project_slug = "".join(character for character in project_name if character.isalnum() or character in "-_.")
    project_slug = project_slug.strip("._") or "rescue"
    core_closeup_fraction = float(config.get("core_closeup_fraction", 0.4))
    target_free_fraction = float(config.get("target_free_fraction", 0.1))
    if not 0.0 <= core_closeup_fraction <= 1.0 or not 0.0 <= target_free_fraction <= 1.0:
        raise SystemExit("core_closeup_fraction and target_free_fraction must be between 0 and 1")
    core_targets = [target for target in targets if int(target.get("class_id", -1)) == 1]
    if not core_targets and core_closeup_fraction:
        print("No core_supply object found; core close-up sampling is disabled", flush=True)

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
            split = "val" if index % 5 == 0 else "train"
            filename = f"{project_slug}_{index + 1:06d}"
            image_path = output_dir / "images" / split / f"{filename}{suffix}"
            label_path = output_dir / "labels" / split / f"{filename}.txt"
            if image_path.exists() and label_path.exists() and not args.overwrite:
                continue

        place_targets(targets, rng, config.get("include_safety_class", False))
        target_free = not preview_only and rng.random() < target_free_fraction
        core_closeup = (
            not target_free and bool(core_targets)
            and rng.random() < core_closeup_fraction
        )
        if target_free:
            for target in targets:
                target.hide_render = True
            focus_location = Vector((rng.uniform(-1.0, 1.0), rng.uniform(-1.0, 1.0), 0.0))
        else:
            for target in targets:
                target.hide_render = False
            focus_location = None
        focus_target = rng.choice(core_targets) if core_closeup else None
        set_camera_pose(camera, targets, rng, args.fov,
                        float(config.get("camera_height", 0.75)),
                        float(config.get("height_spread", 0.35)),
                        focus_target=focus_target,
                        focus_location=focus_location,
                        closeup=core_closeup)
        set_lighting(scene, rng, float(config.get("light_strength", 0.8)))
        scene.render.filepath = str(image_path.with_suffix(""))
        try:
            bpy.ops.render.render(write_still=True)
        finally:
            for target in targets:
                target.hide_render = False
        visible_targets = [] if target_free else targets
        labels = projected_labels(scene, visible_targets, config.get("include_safety_class", False), class_names)
        label_path.write_text(
            "".join(f"{class_id} {x:.6f} {y:.6f} {width:.6f} {height:.6f}\n" for class_id, x, y, width, height in labels),
            encoding="utf-8",
        )
        sample_kind = "target-free" if target_free else ("core close-up" if core_closeup else "full scene")
        print(f"[{index + 1}/{sample_count}] {split}/{image_path.name}: {len(labels)} labels ({sample_kind})")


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
