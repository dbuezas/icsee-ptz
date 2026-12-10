@ Fast binary dump over the XM530's PL011 UART, started with "go".
@ Only READS memory. Protocol (the Mac drives the timing):
@  1. waits until the UART has finished sending the echo of "go"
@  2. switches the UART to the new speed (IBRD/FBRD from params)
@  3. waits for a 'G' byte from the Mac (already at the new speed)
@  4. sends "XMDP" + len bytes from src
@  5. waits for a 'D' byte from the Mac, goes back to the old speed and returns to u-boot
@ If the new speed does not work, it waits for 'G' forever:
@ the smart plug watchdog restarts it (no flash write is involved).
    .arm
    .global _start
_start:
    push    {r4-r11, lr}
    adr     r12, params
    ldr     r4, [r12, #0]       @ UART base
    ldr     r5, [r12, #4]       @ src
    ldr     r6, [r12, #8]       @ len
    ldr     r7, [r12, #12]      @ new IBRD
    ldr     r8, [r12, #16]      @ new FBRD
    bl      wait_idle
    ldr     r9, [r4, #0x24]     @ old IBRD
    ldr     r10, [r4, #0x28]    @ old FBRD
    mov     r0, r7
    mov     r1, r8
    bl      setbaud
wait_g:
    ldr     r0, [r4, #0x18]
    tst     r0, #0x10           @ RXFE: receive FIFO empty
    bne     wait_g
    ldr     r0, [r4]
    and     r0, r0, #0xff
    cmp     r0, #'G'
    bne     wait_g
    adr     r11, magic
    mov     r2, #4
hdr:
    ldr     r0, [r4, #0x18]
    tst     r0, #0x20           @ TXFF: transmit FIFO full
    bne     hdr
    ldrb    r0, [r11], #1
    str     r0, [r4]
    subs    r2, r2, #1
    bne     hdr
send:
    cmp     r6, #0
    beq     done
1:  ldr     r0, [r4, #0x18]
    tst     r0, #0x20
    bne     1b
    ldrb    r0, [r5], #1
    str     r0, [r4]
    sub     r6, r6, #1
    b       send
done:
    bl      wait_idle
wait_d:
    ldr     r0, [r4, #0x18]
    tst     r0, #0x10
    bne     wait_d
    ldr     r0, [r4]
    and     r0, r0, #0xff
    cmp     r0, #'D'
    bne     wait_d
    mov     r0, r9
    mov     r1, r10
    bl      setbaud
    mov     r0, #0
    pop     {r4-r11, pc}

wait_idle:                      @ waits until the FIFO is empty and the last byte is out
    ldr     r0, [r4, #0x18]
    tst     r0, #0x08           @ BUSY
    bne     wait_idle
    bx      lr

setbaud:                        @ r0=IBRD r1=FBRD; uses r2, r3
    ldr     r3, [r4, #0x30]     @ CR
    mov     r2, #0
    str     r2, [r4, #0x30]     @ UART off
    str     r0, [r4, #0x24]
    str     r1, [r4, #0x28]
    ldr     r2, [r4, #0x2c]
    str     r2, [r4, #0x2c]     @ writing LCR_H latches the new divisor
    str     r3, [r4, #0x30]     @ UART back on
    bx      lr

magic:
    .ascii  "XMDP"
    .align  2
params:                         @ the Mac writes these with mw.l before "go"
    .word   0x10030000          @ +0  UART base
    .word   0                   @ +4  src
    .word   0                   @ +8  len
    .word   0                   @ +12 new IBRD
    .word   0                   @ +16 new FBRD
