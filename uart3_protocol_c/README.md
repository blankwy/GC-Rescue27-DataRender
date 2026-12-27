# K230 UART3 C 帧库

这个目录提供当前 K230 视觉帧协议的可移植 C99 实现。库不依赖 STM32 HAL、RTOS、动态内存或具体串口驱动，STM32 只需要把收到的字节交给流式解析器，再把编码后的字节交给自己的 UART 发送函数。

## 文件

- `k230_uart3_protocol.h` 公共 API、协议常量和数据结构
- `k230_uart3_protocol.c` CRC、帧编码、流式解析和类型化 payload 编解码

## 协议支持

- 帧头 `AA 55`
- 协议版本 `01`
- 小端序 `sequence` 和 `payload_length`
- CRC-16/MODBUS，覆盖 `version` 到 payload
- 检测结果 `0x01`
- 设备状态 `0x02`
- 控制命令 `0x80`
- 命令 ACK `0x81`

## STM32 接收示例

```c
#include "k230_uart3_protocol.h"

static k230_uart3_parser_t parser;

static void on_frame(const k230_uart3_frame_t *frame, void *user_data)
{
    (void)user_data;

    if (frame->message_type == K230_UART3_TYPE_DETECTION) {
        k230_uart3_detection_t detections[K230_UART3_MAX_DETECTIONS];
        size_t count;

        if (k230_uart3_decode_detection_payload(
                frame->payload, frame->payload_length,
                detections, K230_UART3_MAX_DETECTIONS, &count)
                == K230_UART3_RESULT_OK) {
            /* 使用 frame->sequence、detections 和 count。 */
        }
    }
}

void vision_uart_init(void)
{
    k230_uart3_parser_init(&parser);
}

void vision_uart_rx_bytes(const uint8_t *data, size_t length)
{
    k230_uart3_parser_feed(&parser, data, length, on_frame, NULL);
}
```

解析器支持一个帧被拆成多次接收，也支持一次接收包含多个帧和前导噪声。回调中的 `payload` 指针只在回调执行期间有效。

## STM32 发送示例

```c
uint8_t frame[K230_UART3_MAX_FRAME_SIZE];
size_t frame_length;

if (k230_uart3_encode_command_frame(
        frame, sizeof(frame), 1u, K230_UART3_COMMAND_PAUSE,
        &frame_length) == K230_UART3_RESULT_OK) {
    uart_send_bytes(frame, frame_length);
}
```

生成的暂停帧与协议文档中的序号 `1` 示例一致：

```text
AA 55 01 80 01 00 01 00 01 B9 C0
```

## 编译

库只需要和业务代码一起编译：

```bash
cc -std=c99 -Wall -Wextra -Wpedantic -c k230_uart3_protocol.c
```

工程中应把 `k230_uart3_protocol.c` 加入 STM32 的源文件列表，并把本目录加入头文件搜索路径。
