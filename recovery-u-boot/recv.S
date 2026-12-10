@ Fast binary receive over the XM530's PL011 UART, started with "go". Writes RAM only.
@ Protocol (the Mac drives the timing):
@  1. waits until the UART has finished the echo of "go" and switches to the new speed
@  2. waits for an 'S' from the Mac and answers 'K' (so the Mac knows it switched)
@  3. drops bytes until 0xA5 (start mark), then stores len bytes at dst
@  4. sends 'E' (done), waits for a 'D' from the Mac, goes back to the old speed and returns
@ Receive errors (overrun) are found afterwards with u-boot's crc32.
    .arm
    .global _start
_start:
    push    {r4-r11, lr}
    adr     r12, params
    ldr     r4, [r12, #0]       @ UART base
    ldr     r5, [r12, #4]       @ dst
    ldr     r6, [r12, #8]       @ len
    ldr     r7, [r12, #12]      @ new IBRD
    ldr     r8, [r12, #16]      @ new FBRD
    bl      wait_idle
    ldr     r9, [r4, #0x24]
    ldr     r10, [r4, #0x28]
    mov     r0, r7
    mov     r1, r8
    bl      setbaud
wait_s:
    bl      getc
    cmp     r0, #'S'
    bne     wait_s
    mov     r0, #'K'
    bl      putc
wait_a5:
    bl      getc
    cmp     r0, #0xA5
    bne     wait_a5
rx:
    cmp     r6, #0
    beq     rx_done
1:  ldr     r0, [r4, #0x18]
    tst     r0, #0x10           @ RXFE
    bne     1b
    ldr     r0, [r4]
    strb    r0, [r5], #1
    sub     r6, r6, #1
    b       rx
rx_done:
    mov     r0, #'E'
    bl      putc
    bl      wait_idle
wait_d:
    bl      getc
    cmp     r0, #'D'
    bne     wait_d
    mov     r0, r9
    mov     r1, r10
    bl      setbaud
    mov     r0, #0
    pop     {r4-r11, pc}

getc:                           @ r0 = next received byte
    ldr     r0, [r4, #0x18]
    tst     r0, #0x10
    bne     getc
    ldr     r0, [r4]
    and     r0, r0, #0xff
    bx      lr

putc:                           @ sends r0; uses r1
1:  ldr     r1, [r4, #0x18]
    tst     r1, #0x20
    bne     1b
    str     r0, [r4]
    bx      lr

wait_idle:
    ldr     r0, [r4, #0x18]
    tst     r0, #0x08
    bne     wait_idle
    bx      lr

setbaud:                        @ r0=IBRD r1=FBRD; uses r2, r3
    ldr     r3, [r4, #0x30]
    mov     r2, #0
    str     r2, [r4, #0x30]
    str     r0, [r4, #0x24]
    str     r1, [r4, #0x28]
    ldr     r2, [r4, #0x2c]
    str     r2, [r4, #0x2c]
    str     r3, [r4, #0x30]
    bx      lr

    .align  2
params:                         @ the Mac writes these with mw.l before "go"
    .word   0x10030000          @ +0  UART base
    .word   0                   @ +4  dst
    .word   0                   @ +8  len
    .word   0                   @ +12 new IBRD
    .word   0                   @ +16 new FBRD
