#ifndef K230_UART3_PROTOCOL_H
#define K230_UART3_PROTOCOL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define K230_UART3_FRAME_HEADER_0 0xAAu
#define K230_UART3_FRAME_HEADER_1 0x55u
#define K230_UART3_PROTOCOL_VERSION 0x01u
#define K230_UART3_MAX_PAYLOAD 64u
#define K230_UART3_MAX_DETECTIONS 4u
#define K230_UART3_DETECTION_RECORD_SIZE 10u
#define K230_UART3_STATUS_PAYLOAD_SIZE 30u
#define K230_UART3_FRAME_OVERHEAD 10u
#define K230_UART3_MAX_FRAME_SIZE \
    (K230_UART3_FRAME_OVERHEAD + K230_UART3_MAX_PAYLOAD)
#define K230_UART3_UNKNOWN_MEMORY_KB UINT32_C(0xFFFFFFFF)

typedef enum {
    K230_UART3_TYPE_DETECTION = 0x01,
    K230_UART3_TYPE_STATUS = 0x02,
    K230_UART3_TYPE_COMMAND = 0x80,
    K230_UART3_TYPE_ACK = 0x81,
} k230_uart3_message_type_t;

typedef enum {
    K230_UART3_COMMAND_PAUSE = 0x01,
    K230_UART3_COMMAND_RESUME = 0x02,
    K230_UART3_COMMAND_TAKE_PHOTO = 0x03,
} k230_uart3_command_t;

typedef enum {
    K230_UART3_STATUS_OK = 0x00,
    K230_UART3_STATUS_BAD_COMMAND = 0x01,
    K230_UART3_STATUS_BAD_LENGTH = 0x02,
    K230_UART3_STATUS_OPERATION_FAILED = 0x03,
} k230_uart3_ack_status_t;

typedef enum {
    K230_UART3_RESULT_OK = 0,
    K230_UART3_RESULT_INVALID_ARGUMENT = -1,
    K230_UART3_RESULT_BUFFER_TOO_SMALL = -2,
    K230_UART3_RESULT_PAYLOAD_TOO_LARGE = -3,
    K230_UART3_RESULT_MALFORMED_PAYLOAD = -4,
} k230_uart3_result_t;

typedef struct {
    uint8_t message_type;
    uint16_t sequence;
    const uint8_t *payload;
    uint16_t payload_length;
} k230_uart3_frame_t;

typedef void (*k230_uart3_frame_callback_t)(
    const k230_uart3_frame_t *frame,
    void *user_data);

typedef struct {
    uint8_t buffer[K230_UART3_MAX_FRAME_SIZE];
    size_t buffer_length;
    uint32_t frames_ok;
    uint32_t bad_frames;
    uint32_t discarded_bytes;
} k230_uart3_parser_t;

typedef struct {
    uint8_t class_id;
    uint8_t confidence;
    uint16_t center_x;
    uint16_t center_y;
    uint16_t width;
    uint16_t height;
} k230_uart3_detection_t;

typedef struct {
    uint16_t fps_tenths;
    uint32_t gc_free_kb;
    uint32_t heap_used_kb;
    uint32_t heap_free_kb;
    uint32_t page_used_kb;
    uint32_t page_free_kb;
    uint32_t mmz_used_kb;
    uint32_t mmz_free_kb;
} k230_uart3_status_t;

uint16_t k230_uart3_crc16_modbus(const uint8_t *data, size_t length);

k230_uart3_result_t k230_uart3_encode_frame(
    uint8_t *output,
    size_t output_capacity,
    uint8_t message_type,
    uint16_t sequence,
    const uint8_t *payload,
    uint16_t payload_length,
    size_t *output_length);

void k230_uart3_parser_init(k230_uart3_parser_t *parser);

/*
 * Feed any number of bytes from the transport. The callback is called once
 * for every valid frame. Its payload pointer is valid during the callback.
 * The parser owns the storage and can be reused immediately afterwards.
 */
size_t k230_uart3_parser_feed(
    k230_uart3_parser_t *parser,
    const uint8_t *data,
    size_t length,
    k230_uart3_frame_callback_t callback,
    void *user_data);

k230_uart3_result_t k230_uart3_encode_detection_payload(
    uint8_t *output,
    size_t output_capacity,
    const k230_uart3_detection_t *detections,
    size_t detection_count,
    uint16_t *output_length);

k230_uart3_result_t k230_uart3_decode_detection_payload(
    const uint8_t *payload,
    uint16_t payload_length,
    k230_uart3_detection_t *detections,
    size_t detection_capacity,
    size_t *detection_count);

k230_uart3_result_t k230_uart3_encode_status_payload(
    uint8_t *output,
    size_t output_capacity,
    const k230_uart3_status_t *status,
    uint16_t *output_length);

k230_uart3_result_t k230_uart3_decode_status_payload(
    const uint8_t *payload,
    uint16_t payload_length,
    k230_uart3_status_t *status);

k230_uart3_result_t k230_uart3_decode_command_payload(
    const uint8_t *payload,
    uint16_t payload_length,
    uint8_t *command);

k230_uart3_result_t k230_uart3_decode_ack_payload(
    const uint8_t *payload,
    uint16_t payload_length,
    uint8_t *command,
    uint8_t *status);

k230_uart3_result_t k230_uart3_encode_command_frame(
    uint8_t *output,
    size_t output_capacity,
    uint16_t sequence,
    uint8_t command,
    size_t *output_length);

k230_uart3_result_t k230_uart3_encode_ack_frame(
    uint8_t *output,
    size_t output_capacity,
    uint16_t sequence,
    uint8_t command,
    uint8_t status,
    size_t *output_length);

k230_uart3_result_t k230_uart3_encode_detection_frame(
    uint8_t *output,
    size_t output_capacity,
    uint16_t sequence,
    const k230_uart3_detection_t *detections,
    size_t detection_count,
    size_t *output_length);

k230_uart3_result_t k230_uart3_encode_status_frame(
    uint8_t *output,
    size_t output_capacity,
    uint16_t sequence,
    const k230_uart3_status_t *status,
    size_t *output_length);

#ifdef __cplusplus
}
#endif

#endif
