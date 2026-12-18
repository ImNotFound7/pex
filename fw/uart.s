; 50 MHz, 115200 8N1. UIO0 TX, UIO1 RX. One byte per run.
ctx0: stg mask, 1
      stg oe, 1
      stg out, 1
      sync
      at +20
      pull r0
      ldsr r0
      ldi r1, 8
      stg out, 0
      sync
      at +434
bit:  outl 0
      at +434
      ssr
      djnz r1, bit
      stg out, 1
      at +434
      wait +435
      halt

ctx1: arm 1, fall
      wait p0
      jto bad
      arm none
      at +217, sample
      inr 1
      stsr r0
      shl r0
      jc bad
      ldi r1, 8
rx:   at +434, sample
      inr 1
      djnz r1, rx
      stsr r0
      at +434, sample
      inr 1
      stsr r1
      shl r1
      jnc bad
      push r0
      halt
bad:  fault 2
