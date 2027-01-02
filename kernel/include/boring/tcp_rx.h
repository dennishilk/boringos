#ifndef BORING_TCP_RX_H
#define BORING_TCP_RX_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Bounded IPv4/TCP receive foundation. Not a general socket; driven by the bounded probe. */
#define TCP_RX_CAPACITY 2920U
#define TCP_FIN 0x01U
#define TCP_SYN 0x02U
#define TCP_RST 0x04U
#define TCP_PSH 0x08U
#define TCP_ACK 0x10U
#define TCP_URG 0x20U
#define TCP_ECE 0x40U
#define TCP_CWR 0x80U

struct tcp_tuple {
    uint32_t local_ip, remote_ip;
    uint16_t local_port, remote_port;
};

struct tcp_segment {
    struct tcp_tuple tuple; /* Incoming direction; IP addresses in host integers. */
    uint32_t sequence, acknowledgement;
    uint16_t window;
    uint8_t flags;
    const uint8_t *payload;
    size_t payload_length;
};

/* Input starts at IPv4 header, excludes Ethernet header; link destination
 * validation remains the responsibility of the eventual receive dispatcher. */
bool tcp_parse_ipv4(const uint8_t *packet, size_t length, struct tcp_segment *out);

enum tcp_rx_state { TCP_RX_CLOSED, TCP_RX_SYN_SENT, TCP_RX_ESTABLISHED,
                    TCP_RX_PEER_FIN, TCP_RX_RESET };
enum tcp_rx_action { TCP_RX_IGNORE, TCP_RX_SEND_ACK, TCP_RX_WAS_RESET };
enum tcp_read_result { TCP_READ_DATA, TCP_READ_WOULD_BLOCK, TCP_READ_EOF,
                       TCP_READ_RESET, TCP_READ_INVALID };

struct tcp_rx {
    struct tcp_tuple tuple;
    enum tcp_rx_state state;
    uint32_t send_next, receive_next;
    size_t head, count;
    uint8_t bytes[TCP_RX_CAPACITY];
};

/* Caller supplies the ISN; no ISN generation, timer or wire send here. */
bool tcp_rx_begin(struct tcp_rx *rx, struct tcp_tuple tuple, uint32_t isn);
enum tcp_rx_action tcp_rx_accept(struct tcp_rx *rx, const struct tcp_segment *seg);
enum tcp_read_result tcp_rx_read(struct tcp_rx *rx, uint8_t *out, size_t capacity,
                                 size_t *received);
uint16_t tcp_rx_window(const struct tcp_rx *rx);

#endif
