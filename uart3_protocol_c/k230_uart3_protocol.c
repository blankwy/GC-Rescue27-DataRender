#include "k230_uart3_protocol.h"

#include <string.h>

static void put_u16_le(uint8_t *output, uint16_t value)
{
    output[0] = (uint8_t)(value & 0xFFu);
    output[1] = (uint8_t)(value >> 8);
}

static uint16_t get_u16_le(const uint8_t *input)
{
    return (uint16_t)input[0] | (uint16_t)((uint16_t)input[1] << 8);
}

static void put_u32_le(uint8_t *output, uint32_t value)
{
    output[0] = (uint8_t)(value & 0xFFu);
    output[1] = (uint8_t)(value >> 8);
    output[2] = (uint8_t)(value >> 16);
    output[3] = (uint8_t)(value >> 24);
}

static uint32_t get_u32_le(const uint8_t *input)
{
    return (uint32_t)input[0]
        | ((uint32_t)input[1] << 8)
        | ((uint32_t)input[2] << 16)
        | ((uint32_t)input[3] << 24);
}

uint16_t k230_uart3_crc16_modbus(const uint8_t *data, size_t length)
{
    uint16_t crc = 0xFFFFu;
    size_t index;

    if (data == NULL && length != 0u) {
        return 0u;
    }

    for (index = 0u; index < length; ++index) {
        uint8_t bit;

        crc ^= data[index];
        for (bit = 0u; bit < 8u; ++bit) {
            if ((crc & 1u) != 0u) {
                crc = (uint16_t)((crc >> 1) ^ 0xA001u);
            } else {
                crc >>= 1;
            }
        }
    }

    return crc;
}

k230_uart3_result_t k230_uart3_encode_frame(
    uint8_t *output,
    size_t output_capacity,
    uint8_t message_type,
    uint16_t sequence,
    const uint8_t *payload,
    uint16_t payload_length,
    size_t *output_length)
{
    size_t total_length;
    uint16_t crc;

    if (output_length == NULL || output == NULL
            || (payload == NULL && payload_length != 0u)) {
        return K230_UART3_RESULT_INVALID_ARGUMENT;
    }
    *output_length = 0u;

    if (payload_length > K230_UART3_MAX_PAYLOAD) {
        return K230_UART3_RESULT_PAYLOAD_TOO_LARGE;
    }

    total_length = K230_UART3_FRAME_OVERHEAD + payload_length;
    if (output_capacity < total_length) {
        return K230_UART3_RESULT_BUFFER_TOO_SMALL;
    }

    output[0] = K230_UART3_FRAME_HEADER_0;
    output[1] = K230_UART3_FRAME_HEADER_1;
    output[2] = K230_UART3_PROTOCOL_VERSION;
    output[3] = message_type;
    put_u16_le(output + 4u, sequence);
    put_u16_le(output + 6u, payload_length);
    if (payload_length != 0u) {
        memcpy(output + 8u, payload, payload_length);
    }

    crc = k230_uart3_crc16_modbus(output + 2u, 6u + payload_length);
    put_u16_le(output + 8u + payload_length, crc);
    *output_length = total_length;
    return K230_UART3_RESULT_OK;
}

static void parser_discard(k230_uart3_parser_t *parser, size_t count)
{
    if (count >= parser->buffer_length) {
        parser->buffer_length = 0u;
        return;
    }

    memmove(parser->buffer, parser->buffer + count,
            parser->buffer_length - count);
    parser->buffer_length -= count;
}

static size_t parser_find_header(const k230_uart3_parser_t *parser)
{
    size_t index;

    if (parser->buffer_length < 2u) {
        return parser->buffer_length;
    }

    for (index = 0u; index + 1u < parser->buffer_length; ++index) {
        if (parser->buffer[index] == K230_UART3_FRAME_HEADER_0
                && parser->buffer[index + 1u] == K230_UART3_FRAME_HEADER_1) {
            return index;
        }
    }

    return parser->buffer_length;
}

static size_t parser_process(
    k230_uart3_parser_t *parser,
    k230_uart3_frame_callback_t callback,
    void *user_data)
{
    size_t frame_count = 0u;

    while (parser->buffer_length != 0u) {
        size_t header_index = parser_find_header(parser);
        size_t frame_length;
        uint16_t payload_length;
        uint16_t received_crc;
        uint16_t calculated_crc;
        k230_uart3_frame_t frame;

        if (header_index == parser->buffer_length) {
            if (parser->buffer[parser->buffer_length - 1u]
                    == K230_UART3_FRAME_HEADER_0) {
                parser->discarded_bytes += (uint32_t)(parser->buffer_length - 1u);
                parser->buffer[0] = K230_UART3_FRAME_HEADER_0;
                parser->buffer_length = 1u;
            } else {
                parser->discarded_bytes += (uint32_t)parser->buffer_length;
                parser->buffer_length = 0u;
            }
            return frame_count;
        }

        if (header_index != 0u) {
            parser->discarded_bytes += (uint32_t)header_index;
            parser_discard(parser, header_index);
            continue;
        }

        if (parser->buffer_length < 8u) {
            return frame_count;
        }

        payload_length = get_u16_le(parser->buffer + 6u);
        if (parser->buffer[2] != K230_UART3_PROTOCOL_VERSION
                || payload_length > K230_UART3_MAX_PAYLOAD) {
            ++parser->bad_frames;
            parser_discard(parser, 1u);
            continue;
        }

        frame_length = K230_UART3_FRAME_OVERHEAD + payload_length;
        if (parser->buffer_length < frame_length) {
            return frame_count;
        }

        received_crc = get_u16_le(parser->buffer + frame_length - 2u);
        calculated_crc = k230_uart3_crc16_modbus(
            parser->buffer + 2u, frame_length - 4u);
        if (received_crc != calculated_crc) {
            ++parser->bad_frames;
            parser_discard(parser, 1u);
            continue;
        }

        frame.message_type = parser->buffer[3];
        frame.sequence = get_u16_le(parser->buffer + 4u);
        frame.payload = parser->buffer + 8u;
        frame.payload_length = payload_length;
        ++parser->frames_ok;
        ++frame_count;
        if (callback != NULL) {
            callback(&frame, user_data);
        }
        parser_discard(parser, frame_length);
    }

    return frame_count;
}

void k230_uart3_parser_init(k230_uart3_parser_t *parser)
{
    if (parser != NULL) {
        memset(parser, 0, sizeof(*parser));
    }
}

size_t k230_uart3_parser_feed(
    k230_uart3_parser_t *parser,
    const uint8_t *data,
    size_t length,
    k230_uart3_frame_callback_t callback,
    void *user_data)
{
    size_t index;
    size_t frame_count = 0u;

    if (parser == NULL || (data == NULL && length != 0u)) {
        return 0u;
    }

    for (index = 0u; index < length; ++index) {
        if (parser->buffer_length == sizeof(parser->buffer)) {
            parser->discarded_bytes++;
            parser_discard(parser, 1u);
        }
        parser->buffer[parser->buffer_length++] = data[index];
        frame_count += parser_process(parser, callback, user_data);
    }

    return frame_count;
}

k230_uart3_result_t k230_uart3_encode_detection_payload(
    uint8_t *output,
    size_t output_capacity,
    const k230_uart3_detection_t *detections,
    size_t detection_count,
    uint16_t *output_length)
{
    size_t index;
    size_t payload_length;

    if (output_length == NULL || output == NULL
            || (detections == NULL && detection_count != 0u)) {
        return K230_UART3_RESULT_INVALID_ARGUMENT;
    }
    *output_length = 0u;
    if (detection_count > K230_UART3_MAX_DETECTIONS) {
        return K230_UART3_RESULT_PAYLOAD_TOO_LARGE;
    }

    payload_length = 1u + detection_count * K230_UART3_DETECTION_RECORD_SIZE;
    if (output_capacity < payload_length) {
        return K230_UART3_RESULT_BUFFER_TOO_SMALL;
    }

    output[0] = (uint8_t)detection_count;
    for (index = 0u; index < detection_count; ++index) {
        size_t offset = 1u + index * K230_UART3_DETECTION_RECORD_SIZE;
        const k230_uart3_detection_t *detection = &detections[index];

        if (detection->center_x > 1000u || detection->center_y > 1000u
                || detection->width > 1000u || detection->height > 1000u) {
            return K230_UART3_RESULT_MALFORMED_PAYLOAD;
        }
        output[offset] = detection->class_id;
        output[offset + 1u] = detection->confidence;
        put_u16_le(output + offset + 2u, detection->center_x);
        put_u16_le(output + offset + 4u, detection->center_y);
        put_u16_le(output + offset + 6u, detection->width);
        put_u16_le(output + offset + 8u, detection->height);
    }

    *output_length = (uint16_t)payload_length;
    return K230_UART3_RESULT_OK;
}

k230_uart3_result_t k230_uart3_decode_detection_payload(
    const uint8_t *payload,
    uint16_t payload_length,
    k230_uart3_detection_t *detections,
    size_t detection_capacity,
    size_t *detection_count)
{
    uint8_t count;
    size_t index;

    if (detection_count == NULL || payload == NULL) {
        return K230_UART3_RESULT_INVALID_ARGUMENT;
    }
    *detection_count = 0u;
    if (payload_length < 1u) {
        return K230_UART3_RESULT_MALFORMED_PAYLOAD;
    }

    count = payload[0];
    if (count > K230_UART3_MAX_DETECTIONS
            || payload_length != 1u + (uint16_t)count
                * K230_UART3_DETECTION_RECORD_SIZE) {
        return K230_UART3_RESULT_MALFORMED_PAYLOAD;
    }
    if (count != 0u && (detections == NULL || detection_capacity < count)) {
        return K230_UART3_RESULT_BUFFER_TOO_SMALL;
    }

    for (index = 0u; index < count; ++index) {
        size_t offset = 1u + index * K230_UART3_DETECTION_RECORD_SIZE;
        k230_uart3_detection_t *detection = &detections[index];

        detection->class_id = payload[offset];
        detection->confidence = payload[offset + 1u];
        detection->center_x = get_u16_le(payload + offset + 2u);
        detection->center_y = get_u16_le(payload + offset + 4u);
        detection->width = get_u16_le(payload + offset + 6u);
        detection->height = get_u16_le(payload + offset + 8u);
        if (detection->center_x > 1000u || detection->center_y > 1000u
                || detection->width > 1000u || detection->height > 1000u) {
            return K230_UART3_RESULT_MALFORMED_PAYLOAD;
        }
    }

    *detection_count = count;
    return K230_UART3_RESULT_OK;
}

k230_uart3_result_t k230_uart3_encode_status_payload(
    uint8_t *output,
    size_t output_capacity,
    const k230_uart3_status_t *status,
    uint16_t *output_length)
{
    if (output_length == NULL || output == NULL || status == NULL) {
        return K230_UART3_RESULT_INVALID_ARGUMENT;
    }
    *output_length = 0u;
    if (output_capacity < K230_UART3_STATUS_PAYLOAD_SIZE) {
        return K230_UART3_RESULT_BUFFER_TOO_SMALL;
    }

    put_u16_le(output, status->fps_tenths);
    put_u32_le(output + 2u, status->gc_free_kb);
    put_u32_le(output + 6u, status->heap_used_kb);
    put_u32_le(output + 10u, status->heap_free_kb);
    put_u32_le(output + 14u, status->page_used_kb);
    put_u32_le(output + 18u, status->page_free_kb);
    put_u32_le(output + 22u, status->mmz_used_kb);
    put_u32_le(output + 26u, status->mmz_free_kb);
    *output_length = K230_UART3_STATUS_PAYLOAD_SIZE;
    return K230_UART3_RESULT_OK;
}

k230_uart3_result_t k230_uart3_decode_status_payload(
    const uint8_t *payload,
    uint16_t payload_length,
    k230_uart3_status_t *status)
{
    if (payload == NULL || status == NULL) {
        return K230_UART3_RESULT_INVALID_ARGUMENT;
    }
    if (payload_length != K230_UART3_STATUS_PAYLOAD_SIZE) {
        return K230_UART3_RESULT_MALFORMED_PAYLOAD;
    }

    status->fps_tenths = get_u16_le(payload);
    status->gc_free_kb = get_u32_le(payload + 2u);
    status->heap_used_kb = get_u32_le(payload + 6u);
    status->heap_free_kb = get_u32_le(payload + 10u);
    status->page_used_kb = get_u32_le(payload + 14u);
    status->page_free_kb = get_u32_le(payload + 18u);
    status->mmz_used_kb = get_u32_le(payload + 22u);
    status->mmz_free_kb = get_u32_le(payload + 26u);
    return K230_UART3_RESULT_OK;
}

k230_uart3_result_t k230_uart3_decode_command_payload(
    const uint8_t *payload,
    uint16_t payload_length,
    uint8_t *command)
{
    if (payload == NULL || command == NULL) {
        return K230_UART3_RESULT_INVALID_ARGUMENT;
    }
    if (payload_length != 1u) {
        return K230_UART3_RESULT_MALFORMED_PAYLOAD;
    }
    *command = payload[0];
    return K230_UART3_RESULT_OK;
}

k230_uart3_result_t k230_uart3_decode_ack_payload(
    const uint8_t *payload,
    uint16_t payload_length,
    uint8_t *command,
    uint8_t *status)
{
    if (payload == NULL || command == NULL || status == NULL) {
        return K230_UART3_RESULT_INVALID_ARGUMENT;
    }
    if (payload_length != 2u) {
        return K230_UART3_RESULT_MALFORMED_PAYLOAD;
    }
    *command = payload[0];
    *status = payload[1];
    return K230_UART3_RESULT_OK;
}

k230_uart3_result_t k230_uart3_encode_command_frame(
    uint8_t *output,
    size_t output_capacity,
    uint16_t sequence,
    uint8_t command,
    size_t *output_length)
{
    return k230_uart3_encode_frame(
        output, output_capacity, K230_UART3_TYPE_COMMAND, sequence,
        &command, 1u, output_length);
}

k230_uart3_result_t k230_uart3_encode_ack_frame(
    uint8_t *output,
    size_t output_capacity,
    uint16_t sequence,
    uint8_t command,
    uint8_t status,
    size_t *output_length)
{
    uint8_t payload[2];

    payload[0] = command;
    payload[1] = status;
    return k230_uart3_encode_frame(
        output, output_capacity, K230_UART3_TYPE_ACK, sequence,
        payload, sizeof(payload), output_length);
}

k230_uart3_result_t k230_uart3_encode_detection_frame(
    uint8_t *output,
    size_t output_capacity,
    uint16_t sequence,
    const k230_uart3_detection_t *detections,
    size_t detection_count,
    size_t *output_length)
{
    uint8_t payload[1u + K230_UART3_MAX_DETECTIONS
        * K230_UART3_DETECTION_RECORD_SIZE];
    uint16_t payload_length;
    k230_uart3_result_t result;

    result = k230_uart3_encode_detection_payload(
        payload, sizeof(payload), detections, detection_count,
        &payload_length);
    if (result != K230_UART3_RESULT_OK) {
        return result;
    }
    return k230_uart3_encode_frame(
        output, output_capacity, K230_UART3_TYPE_DETECTION, sequence,
        payload, payload_length, output_length);
}

k230_uart3_result_t k230_uart3_encode_status_frame(
    uint8_t *output,
    size_t output_capacity,
    uint16_t sequence,
    const k230_uart3_status_t *status,
    size_t *output_length)
{
    uint8_t payload[K230_UART3_STATUS_PAYLOAD_SIZE];
    uint16_t payload_length;
    k230_uart3_result_t result;

    result = k230_uart3_encode_status_payload(
        payload, sizeof(payload), status, &payload_length);
    if (result != K230_UART3_RESULT_OK) {
        return result;
    }
    return k230_uart3_encode_frame(
        output, output_capacity, K230_UART3_TYPE_STATUS, sequence,
        payload, payload_length, output_length);
}
