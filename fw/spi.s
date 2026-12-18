; Mode 0, 1 MHz from 50 MHz. UIO0 SCK, UIO1 MOSI, UIO2 CS_n, UIO3 MISO.
ctx0: pull r0
      ldsr r0
      ldi r1, 8
      stg mask, 7
      stg oe, 7
      stg out, 4
      sync
      at +20
      stg out, 0
      outb 1
      at +25
bit:  stg out, 1
      outb 1
      at +25, sample
      inb 3
      stg out, 0
      outb 1
      at +25
      djnz r1, bit
      stsr r0
      push r0
      stg out, 4
      at +25
      wait +25
      halt
ctx1: halt
