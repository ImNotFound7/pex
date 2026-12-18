; One addressed write. SCL=0 SDA=1, both open drain. P2 bounds inter-edge waits.
ctx0: stg mask, 3
      arm 1, fall
      wait p2
      jto missing0
      stg mask, 0
      at +20, sample
      inb 0
      stsr r0
      cmpi r0, 1
      jnz ignore
      call byte
      stsr r0
      cmpi r0, 0xa0
      jnz ignore
      call ack
      ; REF is the fall ending the address ACK. Release SDA while holding SCL.
      stg out, 2
      at p0
      stg out, 3
      at p1
      call byte
      stsr r0
      push r0
      call ack
      stg out, 3
      at p0
      arm 0, rise
      wait p2
      jto missing0
      arm 1, rise
      wait p2
      jto missing0
      stg mask, 0
      at +20, sample
      inb 0
      stsr r0
      ldi r1, 1
      and r0, r1
      jz missing0
ignore: halt
missing0: fault 1

byte: stg mask, 0
      ldi r1, 8
      arm 0, rise
read: wait p2
      jto missing0
      at +20, sample
      inb 1
      djnz r1, read
      ret

ack:  arm 0, fall
      wait p2
      jto missing0
      stg mask, 3
      stg out, 1
      at p0
      wait p2
      jto missing0
      ret

; SCL starts high. Edge 20 clocks the first data bit.
ctx1: arm 0, either
      ldi r0, 20
edge: wait p0
      jto missing
      djnz r0, edge
      wait p1
      jnto short
      wait p2
      jto missing
      ldi r1, 0
      jmp done
short: ldi r1, 1
      jmp done
missing: ldi r1, 2
done: arm none
      push r1
      halt
