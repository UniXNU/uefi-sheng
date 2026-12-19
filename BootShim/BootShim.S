_Head:
  adr   x1, _Payload    /* Set _Entry address */
  b     _Start          /* Jump to the real code */

#if REQUIRES_KERNEL_HEADER == 1
_StackBase:
  .quad FD_BASE         /* Text Offset */

_StackSize:
  .quad FD_SIZE + (_Payload - _Head) /* Complete shim and payload */
  .quad 0               /* Flags */
  .quad 0               /* Reserved */
  .quad 0               /* Reserved */
  .quad 0               /* Reserved */
  .ascii "ARM\x64"      /* ARM64 Magic */
  .long 0               /* Reserved */
#endif

_Start:
  mov   x11, x1          /* Save _Payload (source FD base) */
  mov   x4, x1
  ldr   x5, =FD_BASE
  cmp   x4, x5
  beq   _Entry
  ldr   x6,  =FD_SIZE

_CopyLoop:
  ldp   x2, x3, [x4], #16
  stp   x2, x3, [x5], #16
  subs  x6, x6, #16
  b.ne  _CopyLoop
  ldr   x5, =FD_BASE

_Entry:
  /* Record optional embedded UNXNFAT1 payload right after SILICIUM_UEFI.fd
     into the 24-byte mailbox at 0xA70FF000 (inside FD Reserved). */
  ldr   x12, =0xA70FF000
  mov   x13, xzr
  str   x13, [x12]
  str   x13, [x12, #8]
  str   x13, [x12, #16]
  ldr   x14, =FD_SIZE
  add   x14, x11, x14
  ldr   x15, [x14]
  ldr   x16, =0x315441464E584E55  /* "UNXNFAT1" */
  cmp   x15, x16
  b.ne  _NoEmbeddedRd
  ldr   w17, [x14, #20]           /* chunk count */
  cbz   w17, _NoEmbeddedRd
  cmp   w17, #1024
  b.hi  _NoEmbeddedRd
  sub   w17, w17, #1
  add   x15, x14, #24
  add   x15, x15, x17, lsl #3
  ldr   w16, [x15]                /* last chunk offset */
  ldr   w17, [x15, #4]            /* last chunk length */
  add   x16, x16, x17
  add   x16, x16, #4095
  bic   x16, x16, #4095
  ldr   x15, =0x314B44524E584E55  /* "UNXNRDK1" */
  str   x15, [x12]
  str   x14, [x12, #8]
  str   x16, [x12, #16]
_NoEmbeddedRd:
  dc    cvac, x12
  dsb   sy
  /* Publish the copied instructions before executing them. */
  dsb   sy
  mrs   x9, ctr_el0
  ubfx  x9, x9, #16, #4
  mov   x10, #4
  lsl   x9, x10, x9
  sub   x10, x9, #1
  bic   x8, x5, x10
  ldr   x7, =FD_SIZE
  add   x7, x5, x7

_CleanLoop:
  dc    cvac, x8
  add   x8, x8, x9
  cmp   x8, x7
  b.lo  _CleanLoop
  dsb   sy
  ic    iallu
  dsb   sy
  isb
  br    x5

_Dead:
  b     _Dead

.text
.ltorg
.align 4

_Payload:
