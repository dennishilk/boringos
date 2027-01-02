#include <boring/tcp_rx.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned checks, failures;
#define CHECK(x) do { ++checks; if (!(x)) { ++failures;     fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); } } while (0)

static const struct tcp_tuple tuple = {0xc000020fU, 0xc0000250U, 12345U, 80U};
static void put16(uint8_t *p, uint16_t n) { p[0]=(uint8_t)(n>>8); p[1]=(uint8_t)n; }
static void put32(uint8_t *p, uint32_t n) { put16(p,(uint16_t)(n>>16)); put16(p+2,(uint16_t)n); }
/* Independent fixture checksum uses byte-index parity and end-around carry. */
static uint16_t checksum(const uint8_t *p, size_t n) {
    unsigned sum=0;
    for (size_t i=0;i<n;++i) {
        sum += (unsigned)p[i] << ((i&1U) ? 0U : 8U);
        if (sum>65535U) sum=(sum&65535U)+1U;
    }
    return (uint16_t)~sum;
}
static void fix(uint8_t *p, size_t n) {
    uint8_t pseudo[1512]={0};
    size_t ihl=(size_t)(p[0]&15U)*4U, tcp=n-ihl;
    p[10]=p[11]=0; put16(p+10,checksum(p,ihl));
    p[ihl+16]=p[ihl+17]=0;
    memcpy(pseudo,p+12,8); pseudo[9]=6; put16(pseudo+10,(uint16_t)tcp);
    memcpy(pseudo+12,p+ihl,tcp); put16(p+ihl+16,checksum(pseudo,12+tcp));
}
static size_t packet(uint8_t *p, uint32_t seq, uint32_t ack, uint8_t flags,
                     const uint8_t *data, size_t len, bool opts) {
    size_t n=40U+len+(opts?4U:0U);
    memset(p,0,n); p[0]=0x45; put16(p+2,(uint16_t)n); p[6]=0x40; p[8]=64; p[9]=6;
    put32(p+12,tuple.remote_ip); put32(p+16,tuple.local_ip);
    put16(p+20,tuple.remote_port); put16(p+22,tuple.local_port);
    put32(p+24,seq); put32(p+28,ack); p[32]=opts?0x60:0x50; p[33]=flags; put16(p+34,4096);
    if (opts) { p[40]=2; p[41]=4; put16(p+42,1460); }
    if (len) memcpy(p+40+(opts?4U:0U),data,len);
    fix(p,n); return n;
}
static void parse_tests(void) {
    uint8_t p[1500]; struct tcp_segment s={0};
    const uint8_t data[]={0,0x1b,0xff};
    size_t n=packet(p,0xfffffffeU,123,TCP_ACK|TCP_PSH,data,sizeof(data),true);
    CHECK(tcp_parse_ipv4(p,n,&s));
    CHECK(s.tuple.local_ip==tuple.local_ip && s.tuple.remote_ip==tuple.remote_ip);
    CHECK(s.tuple.local_port==12345 && s.tuple.remote_port==80);
    CHECK(s.sequence==0xfffffffeU && s.acknowledgement==123 && s.window==4096);
    CHECK(s.flags==(TCP_ACK|TCP_PSH) && s.payload_length==3 && !memcmp(s.payload,data,3));
    for(size_t i=0;i<n;++i) CHECK(!tcp_parse_ipv4(p,i,&s));
    CHECK(!tcp_parse_ipv4(NULL,n,&s)); CHECK(!tcp_parse_ipv4(p,n,NULL));
    p[n-1]^=1; CHECK(!tcp_parse_ipv4(p,n,&s)); p[n-1]^=1;
    p[8]^=1; CHECK(!tcp_parse_ipv4(p,n,&s)); p[8]^=1;
    p[6]=0x20; fix(p,n); CHECK(!tcp_parse_ipv4(p,n,&s));
    p[6]=0; p[7]=1; fix(p,n); CHECK(!tcp_parse_ipv4(p,n,&s));
    p[6]=0x80; p[7]=0; fix(p,n); CHECK(!tcp_parse_ipv4(p,n,&s));
    p[6]=0x40; p[9]=17; fix(p,n); CHECK(!tcp_parse_ipv4(p,n,&s)); p[9]=6;
    p[32]=0x40; fix(p,n); CHECK(!tcp_parse_ipv4(p,n,&s));
    p[32]=0xf0; fix(p,n); CHECK(!tcp_parse_ipv4(p,n,&s));
    p[32]=0x61; fix(p,n); CHECK(!tcp_parse_ipv4(p,n,&s));
    p[32]=0x60; p[41]=0; fix(p,n); CHECK(!tcp_parse_ipv4(p,n,&s));
    p[41]=5; fix(p,n); CHECK(!tcp_parse_ipv4(p,n,&s)); p[41]=4;
    put16(p+20,0); fix(p,n); CHECK(!tcp_parse_ipv4(p,n,&s));
    /* Valid IPv4 options and trailing Ethernet padding beyond IP total. */
    n=packet(p,42,123,TCP_ACK,data,sizeof(data),false);
    memmove(p+24,p+20,n-20); memset(p+20,1,4); p[0]=0x46; n+=4;
    put16(p+2,(uint16_t)n); fix(p,n);
    CHECK(tcp_parse_ipv4(p,n+10,&s) && s.payload_length==3);
    /* All 256 combinations of header byte and all truncated lengths. */
    for(unsigned b=0;b<256;++b) {
        p[36]=(uint8_t)b; fix(p,n);
        bool ok=tcp_parse_ipv4(p,n,&s);
        CHECK(ok== (b==0x50));
    }
}
static enum tcp_rx_action inject(struct tcp_rx *rx,uint32_t seq,uint32_t ack,
                                 uint8_t flags,const uint8_t *data,size_t len) {
    uint8_t p[1500]; struct tcp_segment s;
    size_t n=packet(p,seq,ack,flags,data,len,false);
    if(!tcp_parse_ipv4(p,n,&s)) { CHECK(false); return TCP_RX_IGNORE; }
    return tcp_rx_accept(rx,&s);
}
static void stream_tests(void) {
    struct tcp_rx rx={0}; uint8_t out[7]={0}; size_t got=99,total=0;
    const uint8_t data[]={0,'A',0xff,'B','C',0x1b,'D'};
    CHECK(tcp_rx_begin(&rx,tuple,UINT32_MAX));
    CHECK(rx.send_next==0 && rx.state==TCP_RX_SYN_SENT);
    CHECK(inject(&rx,UINT32_MAX-2U,1,TCP_SYN|TCP_ACK,NULL,0)==TCP_RX_IGNORE);
    CHECK(rx.state==TCP_RX_SYN_SENT);
    CHECK(inject(&rx,UINT32_MAX-2U,0,TCP_SYN|TCP_ACK,NULL,0)==TCP_RX_SEND_ACK);
    CHECK(rx.receive_next==UINT32_MAX-1U && tcp_rx_window(&rx)==TCP_RX_CAPACITY);
    CHECK(inject(&rx,UINT32_MAX-2U,0,TCP_SYN|TCP_ACK,NULL,0)==TCP_RX_SEND_ACK);
    CHECK(rx.receive_next==UINT32_MAX-1U && rx.count==0);
    CHECK(inject(&rx,UINT32_MAX-3U,0,TCP_SYN|TCP_ACK,NULL,0)==TCP_RX_IGNORE);
    CHECK(tcp_rx_read(&rx,out,2,&got)==TCP_READ_WOULD_BLOCK && got==0);
    CHECK(inject(&rx,1,0,TCP_ACK,data+3,4)==TCP_RX_SEND_ACK && rx.count==0);
    CHECK(inject(&rx,UINT32_MAX-1U,0,TCP_ACK,data,3)==TCP_RX_SEND_ACK);
    CHECK(rx.receive_next==1 && rx.count==3);
    CHECK(inject(&rx,1,1,TCP_ACK|TCP_FIN,data+3,4)==TCP_RX_IGNORE);
    CHECK(inject(&rx,1,0,TCP_ACK|TCP_FIN,data+3,4)==TCP_RX_SEND_ACK);
    CHECK(rx.receive_next==6 && rx.count==7 && rx.state==TCP_RX_PEER_FIN);
    CHECK(inject(&rx,1,0,TCP_ACK|TCP_FIN,data+3,4)==TCP_RX_SEND_ACK);
    CHECK(rx.receive_next==6 && rx.count==7);
    CHECK(tcp_rx_read(&rx,NULL,2,&got)==TCP_READ_INVALID && rx.count==7);
    CHECK(tcp_rx_read(&rx,out,0,&got)==TCP_READ_INVALID && rx.count==7);
    while(total<7) {
        size_t cap=7-total<2?7-total:2;
        enum tcp_read_result res=tcp_rx_read(&rx,out+total,cap,&got);
        CHECK(res==TCP_READ_DATA && got>0 && got<=cap);
        if(res!=TCP_READ_DATA || !got) break;
        total+=got;
    }
    CHECK(total==7 && !memcmp(data,out,7));
    CHECK(tcp_rx_read(&rx,out,2,&got)==TCP_READ_EOF && got==0);
    CHECK(tcp_rx_read(&rx,out,2,&got)==TCP_READ_EOF && got==0);
    CHECK(inject(&rx,5,0,TCP_RST,NULL,0)==TCP_RX_IGNORE);
    CHECK(inject(&rx,6,0,TCP_RST,NULL,0)==TCP_RX_WAS_RESET);
    CHECK(tcp_rx_read(&rx,out,2,&got)==TCP_READ_RESET && got==0);
    CHECK(tcp_rx_begin(&rx,tuple,100));
    CHECK(inject(&rx,0,100,TCP_RST|TCP_ACK,NULL,0)==TCP_RX_IGNORE);
    CHECK(inject(&rx,0,101,TCP_RST|TCP_ACK,NULL,0)==TCP_RX_WAS_RESET);
}
static void window_tests(void) {
    struct tcp_rx rx={0}; uint8_t data[1460],out[1460]; size_t got;
    for(size_t i=0;i<sizeof(data);++i) data[i]=(uint8_t)(i%251);
    CHECK(tcp_rx_begin(&rx,tuple,100));
    CHECK(inject(&rx,99,101,TCP_SYN|TCP_ACK,NULL,0)==TCP_RX_SEND_ACK);
    struct tcp_segment wrong={.tuple=tuple,.sequence=100,.acknowledgement=101,
        .flags=TCP_ACK,.payload=data,.payload_length=1};
    wrong.tuple.local_port++;
    CHECK(tcp_rx_accept(&rx,&wrong)==TCP_RX_IGNORE && rx.count==0);
    CHECK(inject(&rx,100,101,TCP_ACK,data,1460)==TCP_RX_SEND_ACK);
    CHECK(inject(&rx,1560,101,TCP_ACK,data,1460)==TCP_RX_SEND_ACK);
    CHECK(tcp_rx_window(&rx)==0 && rx.receive_next==3020);
    CHECK(inject(&rx,3020,101,TCP_ACK,data,1)==TCP_RX_SEND_ACK && rx.receive_next==3020);
    CHECK(inject(&rx,3020,101,TCP_ACK|TCP_FIN,NULL,0)==TCP_RX_SEND_ACK && rx.state==TCP_RX_ESTABLISHED);
    CHECK(tcp_rx_read(&rx,out,1460,&got)==TCP_READ_DATA && got==1460 && !memcmp(data,out,1460));
    CHECK(tcp_rx_window(&rx)==1460);
    CHECK(inject(&rx,3020,101,TCP_ACK,data,1460)==TCP_RX_SEND_ACK && tcp_rx_window(&rx)==0);
    for(unsigned i=0;i<2;++i) CHECK(tcp_rx_read(&rx,out,1460,&got)==TCP_READ_DATA && got==1460 && !memcmp(data,out,1460));
    CHECK(tcp_rx_window(&rx)==TCP_RX_CAPACITY);
    CHECK(inject(&rx,4480,101,TCP_ACK,NULL,0)==TCP_RX_IGNORE);
    CHECK(inject(&rx,4480,101,TCP_ACK|TCP_FIN,NULL,0)==TCP_RX_SEND_ACK && rx.receive_next==4481);
    CHECK(tcp_rx_read(&rx,out,1460,&got)==TCP_READ_EOF);
}
int main(void) {
    parse_tests(); stream_tests(); window_tests();
    printf("tcp-rx-host-test: %u checks, %u failures\n",checks,failures);
    return failures?EXIT_FAILURE:EXIT_SUCCESS;
}
