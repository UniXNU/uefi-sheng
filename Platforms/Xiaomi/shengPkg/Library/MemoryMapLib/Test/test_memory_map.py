#!/usr/bin/env python3
"""Host qualification of ShengPrepareMemoryMap() R1 ("Kernel" 0xA8000000+256 MiB reclaim)."""
from pathlib import Path
import ctypes
import struct
import subprocess
import tempfile

MM_DIR = Path(__file__).resolve().parent.parent


def build_fdt(memory_ranges, reserved_nodes, memreserve, initrd_start, initrd_end, mpss_disabled=True, ddr_size=8):
    """Build a valid v17 FDT matching sheng 8 GiB layout."""
    strings = bytearray()
    str_off = {}

    def add_str(s):
        if s not in str_off:
            str_off[s] = len(strings)
            strings.extend(s.encode('ascii') + b'\x00')
        return str_off[s]

    dt = bytearray()

    def begin_node(name):
        dt.extend(struct.pack('>I', 1))
        raw = name.encode('ascii') + b'\x00'
        dt.extend(raw)
        while len(dt) % 4:
            dt.append(0)

    def end_node():
        dt.extend(struct.pack('>I', 2))

    def prop(name, val):
        dt.extend(struct.pack('>III', 3, len(val), add_str(name)))
        dt.extend(val)
        while len(dt) % 4:
            dt.append(0)

    begin_node('')
    prop('#address-cells', struct.pack('>I', 2))
    prop('#size-cells', struct.pack('>I', 2))

    begin_node('memory')
    prop('device_type', b'memory\x00')
    prop('ddr_size', struct.pack('>I', ddr_size))
    reg = b''.join(struct.pack('>QQ', base, size) for base, size in memory_ranges)
    prop('reg', reg)
    end_node()

    begin_node('chosen')
    prop('linux,initrd-start', struct.pack('>Q', initrd_start))
    prop('linux,initrd-end', struct.pack('>Q', initrd_end))
    end_node()

    begin_node('reserved-memory')
    prop('#address-cells', struct.pack('>I', 2))
    prop('#size-cells', struct.pack('>I', 2))
    for name, ranges, status in reserved_nodes:
        begin_node(name)
        if ranges:
            prop('reg', b''.join(struct.pack('>QQ', b, s) for b, s in ranges))
        if status is not None:
            prop('status', status.encode('ascii') + b'\x00')
        end_node()
    if mpss_disabled:
        begin_node('mpss_region@89800000')
        prop('reg', struct.pack('>QQ', 0x89800000, 0x10800000))
        prop('status', b'disabled\x00')
        end_node()
    end_node()

    end_node()
    dt.extend(struct.pack('>I', 9))  # FDT_END

    rsv = b''.join(struct.pack('>QQ', b, s) for b, s in memreserve) + struct.pack('>QQ', 0, 0)
    off_rsv = 40
    off_struct = off_rsv + len(rsv)
    off_strings = off_struct + len(dt)
    total = off_strings + len(strings)
    hdr = struct.pack('>IIIIIIIIII', 0xD00DFEED, total, off_struct, off_strings, off_rsv,
                      17, 16, 0, len(strings), len(dt))
    return hdr + rsv + dt + strings


class Descriptor(ctypes.Structure):
    _fields_ = [
        ('Name', ctypes.c_char * 32),
        ('Address', ctypes.c_uint64),
        ('Length', ctypes.c_uint64),
        ('HobOption', ctypes.c_uint32),
        ('ResourceType', ctypes.c_uint32),
        ('ResourceAttribute', ctypes.c_uint32),
        ('MemoryType', ctypes.c_uint32),
        ('ArmAttributes', ctypes.c_uint32),
    ]


NO_HOB, ADD_MEM, ADD_DEV, HOB_ONLY = 0, 1, 2, 3
SYS_MEM, MEM_RES, MMAP_IO = 0, 1, 2
RESERV, BS_DATA, RT_DATA, CONV, MMIO = 0, 4, 6, 7, 11


def compile_host(work: Path, extra_cflags=()):
    inc = work / 'Library'
    inc.mkdir(parents=True)
    (inc / 'MemoryMapLib.h').write_text(r'''
#pragma once
#include <stdint.h>
#include <stddef.h>
typedef uint8_t UINT8; typedef uint16_t UINT16; typedef uint32_t UINT32; typedef uint64_t UINT64;
typedef int32_t INT32; typedef size_t UINTN; typedef char CHAR8; typedef int BOOLEAN;
typedef void VOID; typedef uint64_t EFI_PHYSICAL_ADDRESS;
#define STATIC static
#define CONST const
#define IN
#define OUT
#define TRUE 1
#define FALSE 0
#define MAX_UINT64 UINT64_MAX
#define SIZE_4MB (4U * 1024U * 1024U)
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX_ARM_MEMORY_REGION_DESCRIPTOR_COUNT 128
#define MAX_MEMORY_REGION_NAME_LENGTH 32
typedef enum { NoHob = 0, AddMem = 1, AddDev = 2, HobOnlyNoCacheSetting = 3 } EFI_MEMORY_HOB_OPTION;
typedef enum { SYS_MEM = 0, MEM_RES = 1, MMAP_IO = 2 } EFI_RESOURCE_TYPE;
typedef uint32_t EFI_RESOURCE_ATTRIBUTE_TYPE;
typedef enum { Reserv = 0, BsData = 4, RtData = 6, Conv = 7, MmIO = 11 } EFI_MEMORY_TYPE;
typedef uint32_t ARM_MEMORY_REGION_ATTRIBUTES;
#define SYS_MEM_CAP 1U
#define UNCACHEABLE 2U
#define INITIALIZED 4U
#define WRITE_BACK 1U
#define WRITE_BACK_XN 2U
#define WRITE_THROUGH_XN 3U
#define UNCACHED_UNBUFFERED_XN 4U
#define NS_DEVICE 5U
typedef struct {
  CHAR8 Name[MAX_MEMORY_REGION_NAME_LENGTH];
  EFI_PHYSICAL_ADDRESS Address;
  UINT64 Length;
  EFI_MEMORY_HOB_OPTION HobOption;
  EFI_RESOURCE_TYPE ResourceType;
  EFI_RESOURCE_ATTRIBUTE_TYPE ResourceAttribute;
  EFI_MEMORY_TYPE MemoryType;
  ARM_MEMORY_REGION_ATTRIBUTES ArmAttributes;
} EFI_MEMORY_REGION_DESCRIPTOR;
VOID GetMemoryMap(OUT EFI_MEMORY_REGION_DESCRIPTOR **MemoryDescriptor, OUT UINT8 *MemoryDescriptorCount);
''')
    (inc / 'BaseLib.h').write_text(r'''
#pragma once
#include <string.h>
static inline int AsciiStrCmp(const char *a, const char *b) { return strcmp(a, b); }
static inline uint32_t ReadUnaligned32(const void *p) { uint32_t v; memcpy(&v, p, 4); return v; }
static inline uint64_t ReadUnaligned64(const void *p) { uint64_t v; memcpy(&v, p, 8); return v; }
''')
    (inc / 'BaseMemoryLib.h').write_text(r'''
#pragma once
#include <string.h>
static inline void *CopyMem(void *d, const void *s, size_t n) { return memcpy(d, s, n); }
static inline int CompareMem(const void *a, const void *b, size_t n) { return memcmp(a, b, n); }
''')
    (inc / 'FdtLib.h').write_text(r'''
#pragma once
#include <stdint.h>
#include <string.h>
static inline uint32_t Fdt32ToCpu(uint32_t v) { return __builtin_bswap32(v); }
static inline uint64_t Fdt64ToCpu(uint64_t v) { return __builtin_bswap64(v); }
static inline uint32_t fdt_u32(const uint8_t *p) { uint32_t v; memcpy(&v, p, 4); return __builtin_bswap32(v); }
static inline int32_t FdtCheckHeader(const void *fdt) {
  const uint8_t *b = (const uint8_t *)fdt;
  return (fdt && fdt_u32(b) == 0xD00DFEED && fdt_u32(b + 4) >= 40) ? 0 : -1;
}
static inline uint32_t FdtTotalSize(const void *fdt) { return fdt_u32((const uint8_t *)fdt + 4); }
static inline int32_t FdtNextNode(const void *fdt, int32_t off, int32_t *depth) {
  const uint8_t *b = (const uint8_t *)fdt;
  uint32_t so = fdt_u32(b + 8), ss = fdt_u32(b + 36);
  const uint8_t *st = b + so;
  uint32_t pos = (uint32_t)off;
  if (pos >= ss) return -1;
  uint32_t tok = fdt_u32(st + pos);
  if (tok == 1) {
    pos += 4;
    while (pos < ss && st[pos] != 0) pos++;
    pos = (pos + 4) & ~3U;
  }
  while (pos + 4 <= ss) {
    tok = fdt_u32(st + pos);
    if (tok == 1) { if (depth) (*depth)++; return (int32_t)pos; }
    if (tok == 2) { if (depth) (*depth)--; pos += 4; continue; }
    if (tok == 3) { uint32_t len = fdt_u32(st + pos + 4); pos += 12 + ((len + 3) & ~3U); continue; }
    if (tok == 4) { pos += 4; continue; }
    break;
  }
  return -1;
}
static inline int32_t FdtFirstSubnode(const void *fdt, int32_t off) {
  int32_t d = 0;
  int32_t n = FdtNextNode(fdt, off, &d);
  return (n >= 0 && d == 1) ? n : -1;
}
static inline int32_t FdtNextSubnode(const void *fdt, int32_t off) {
  int32_t d = 1;
  int32_t n = off;
  while ((n = FdtNextNode(fdt, n, &d)) >= 0) {
    if (d == 1) return n;
    if (d < 1) return -1;
  }
  return -1;
}
static inline const char *FdtGetName(const void *fdt, int32_t off) {
  const uint8_t *b = (const uint8_t *)fdt;
  return (const char *)(b + fdt_u32(b + 8) + off + 4);
}
static inline int32_t FdtPathOffset(const void *fdt, const char *path) {
  if (strcmp(path, "/") == 0) return 0;
  if (path[0] != '/') return -1;
  int32_t cur = 0;
  const char *p = path + 1;
  while (*p) {
    const char *slash = strchr(p, '/');
    size_t len = slash ? (size_t)(slash - p) : strlen(p);
    int32_t sub = FdtFirstSubnode(fdt, cur);
    int32_t found = -1;
    while (sub >= 0) {
      const char *nm = FdtGetName(fdt, sub);
      if (strlen(nm) == len && memcmp(nm, p, len) == 0) { found = sub; break; }
      sub = FdtNextSubnode(fdt, sub);
    }
    if (found < 0) return -1;
    cur = found;
    p = slash ? slash + 1 : p + len;
  }
  return cur;
}
static inline const void *FdtGetProp(const void *fdt, int32_t off, const char *name, int32_t *len_out) {
  const uint8_t *b = (const uint8_t *)fdt;
  uint32_t so = fdt_u32(b + 8), stro = fdt_u32(b + 12), ss = fdt_u32(b + 36);
  const uint8_t *st = b + so;
  uint32_t pos = (uint32_t)off;
  if (pos >= ss || fdt_u32(st + pos) != 1) return NULL;
  pos += 4;
  while (pos < ss && st[pos] != 0) pos++;
  pos = (pos + 4) & ~3U;
  while (pos + 4 <= ss) {
    uint32_t tok = fdt_u32(st + pos);
    if (tok == 4) { pos += 4; continue; }
    if (tok != 3) break;
    uint32_t len = fdt_u32(st + pos + 4);
    uint32_t nameoff = fdt_u32(st + pos + 8);
    const char *pn = (const char *)(b + stro + nameoff);
    if (strcmp(pn, name) == 0) {
      if (len_out) *len_out = (int32_t)len;
      return st + pos + 12;
    }
    pos += 12 + ((len + 3) & ~3U);
  }
  if (len_out) *len_out = -1;
  return NULL;
}
''')
    harness = work / 'harness.c'
    harness.write_text('''
#include <sys/mman.h>
#include <stdint.h>
#include <string.h>
#include "MemoryMapLib.c"

int run_prepare_at(uint64_t fdt_addr, const void *fdt_bytes, size_t fdt_len,
                   EFI_MEMORY_REGION_DESCRIPTOR *out_desc, uint8_t *out_count) {
  size_t map_len = (fdt_len + 0xfffULL) & ~0xfffULL;
  void *buf = mmap((void *)(uintptr_t)fdt_addr, map_len, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANON | MAP_FIXED, -1, 0);
  if (buf == MAP_FAILED) return -1;
  memcpy(buf, fdt_bytes, fdt_len);
  ShengPrepareMemoryMap(buf);
  EFI_MEMORY_REGION_DESCRIPTOR *descs = NULL;
  uint8_t cnt = 0;
  GetMemoryMap(&descs, &cnt);
  *out_count = cnt;
  memcpy(out_desc, descs, cnt * sizeof(*out_desc));
  int used_prepared = (mPreparedCount != 0) ? 1 : 0;
  munmap(buf, map_len);
  return used_prepared;
}

int run_fallback(EFI_MEMORY_REGION_DESCRIPTOR *out_desc, uint8_t *out_count) {
  ShengPrepareMemoryMap(NULL);
  EFI_MEMORY_REGION_DESCRIPTOR *descs = NULL;
  uint8_t cnt = 0;
  GetMemoryMap(&descs, &cnt);
  *out_count = cnt;
  memcpy(out_desc, descs, cnt * sizeof(*out_desc));
  return (mPreparedCount != 0) ? 1 : 0;
}
''')
    lib = work / 'mm.dylib'
    subprocess.run([
        'clang', '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined', '-fno-sanitize-recover=all',
        '-DSHENG_RD_MAILBOX_ADDR=0',
        *extra_cflags, '-shared', '-fPIC', '-I', str(work), '-I', str(MM_DIR), str(harness), '-o', str(lib)
    ], check=True)
    return ctypes.CDLL(str(lib))


def run_case(lib, fdt_addr, fdt_blob):
    out = (Descriptor * 128)()
    cnt = ctypes.c_uint8(0)
    rc = lib.run_prepare_at(ctypes.c_uint64(fdt_addr), fdt_blob, len(fdt_blob), out, ctypes.byref(cnt))
    assert rc == 1, f'ShengPrepareMemoryMap fell back to static map (rc={rc})'
    return [out[i] for i in range(cnt.value)]


def main():
    with tempfile.TemporaryDirectory() as td:
        lib = compile_host(Path(td))
        mem = [(0x80000000, 0x80000000), (0x880000000, 0x3B500000), (0x8C0000000, 0x140000000)]
        base_reserved = [
            ('hyp_region@80000000', [(0x80000000, 0x011D0000)], 'okay'),
            ('cdsp_secure_heap@82800000', [(0x82800000, 0x04600000)], 'okay'),
            ('splash_region@b8000000', [(0xB8000000, 0x02B00000)], 'okay'),
            ('tz_region@d8000000', [(0xD8000000, 0x0B940000)], 'okay'),
        ]

        # Case 1: Initrd (75 MiB) at 0xAA000000..0xAEB00000 inside "Kernel" 0xA8000000..0xB8000000;
        # FDT placed at 0x8F0000000 (above macOS __PAGEZERO, inside upper bank 0x880000000..0xA00000000).
        fdt_addr = 0x8F0000000
        fdt1 = build_fdt(mem, base_reserved, [], 0xAA000000, 0xAEB00000)
        descs1 = run_case(lib, fdt_addr, fdt1)
        assert len(descs1) < 128, f'Descriptor overflow risk: {len(descs1)}'

        ram_descs = sorted([d for d in descs1 if d.Address >= 0x80000000], key=lambda d: d.Address)
        for i in range(len(ram_descs)):
            assert ram_descs[i].Address % 0x1000 == 0 and ram_descs[i].Length % 0x1000 == 0
            if i > 0:
                prev_end = ram_descs[i - 1].Address + ram_descs[i - 1].Length
                assert prev_end <= ram_descs[i].Address, (
                    f'Overlap: {ram_descs[i-1].Name} {hex(ram_descs[i-1].Address)}..{hex(prev_end)} vs '
                    f'{ram_descs[i].Name} {hex(ram_descs[i].Address)}')

        k_slices = [(d.Address, d.Address + d.Length, d.MemoryType, d.HobOption, d.Name.decode())
                    for d in ram_descs if d.Address < 0xB8000000 and d.Address + d.Length > 0xA8000000]
        expected = [
            (0xA8000000, 0xAA000000, CONV, ADD_MEM, 'FDT RAM'),
            (0xAA000000, 0xAEB00000, RESERV, ADD_MEM, 'Kernel'),
            (0xAEB00000, 0xB8000000, CONV, ADD_MEM, 'FDT RAM'),
        ]
        assert k_slices == expected, f'Mismatch:\ngot={k_slices}\nexp={expected}'
        reclaimed_mib = sum(b - a for a, b, m, _, _ in k_slices if m == CONV) / (1024 * 1024)
        assert 180.0 < reclaimed_mib < 181.5, reclaimed_mib

        # Verify UEFI FD (0xA7000000..0xA8000000) and Display Reserved (0xB8000000..0xBAB00000) untouched
        uefi_descs = [d for d in ram_descs if 0xA7000000 <= d.Address < 0xA8000000]
        assert all(d.MemoryType in (BS_DATA, RT_DATA) for d in uefi_descs)
        gop = [d for d in ram_descs if d.Address == 0xB8000000]
        assert len(gop) == 1 and gop[0].Length == 0x02B00000 and gop[0].MemoryType == RESERV

        fdt_end = (fdt_addr + len(fdt1) + 0xFFF) & ~0xFFF
        fdt_hits = [d for d in ram_descs if d.Address <= fdt_addr and d.Address + d.Length >= fdt_end]
        assert len(fdt_hits) == 1 and fdt_hits[0].MemoryType == RESERV and fdt_hits[0].HobOption == ADD_MEM, fdt_hits

        # Case 2: Extra ABL /reserved-memory and /memreserve/ inside 0xA8000000..0xB8000000 MUST stay Reserv
        extra_res = base_reserved + [('abl_extra@b0000000', [(0xB0000000, 0x01000000)], 'okay')]
        fdt2 = build_fdt(mem, extra_res, [(0xB4000000, 0x00800000)], 0xAA000000, 0xAEB00000)
        descs2 = run_case(lib, fdt_addr, fdt2)
        assert len(descs2) < 128
        for guard_base, guard_len in ((0xB0000000, 0x01000000), (0xB4000000, 0x00800000)):
            hits = [d for d in descs2 if d.Address <= guard_base and d.Address + d.Length >= guard_base + guard_len]
            assert len(hits) == 1 and hits[0].MemoryType == RESERV and hits[0].ResourceType == MEM_RES, hits

        # Case 3: Display Demura gap0 (37 MiB minus 4 KiB dump_display_region@a4a80000) and rmtfs (2.5 MiB when MPSS disabled)
        demura_res = base_reserved + [('dump_display_region@a4a80000', [(0xA4A80000, 0x800)], 'okay')]
        fdt3 = build_fdt(mem, demura_res, [], 0xAA000000, 0xAEB00000, mpss_disabled=True)
        descs3 = run_case(lib, fdt_addr, fdt3)
        assert len(descs3) < 128, f'Descriptor overflow risk: {len(descs3)}'
        demura_slices = sorted(
            [(d.Address, d.Address + d.Length, d.MemoryType) for d in descs3
             if d.Address < 0xA5580000 and d.Address + d.Length > 0xA3080000])
        assert demura_slices == [
            (0xA3080000, 0xA4A80000, CONV),
            (0xA4A80000, 0xA4A81000, RESERV),
            (0xA4A81000, 0xA5580000, CONV),
        ], demura_slices
        rmtfs_on = [d for d in descs3 if d.Address == 0xCCD00000]
        assert len(rmtfs_on) == 1 and rmtfs_on[0].Length == 0x00280000 and rmtfs_on[0].MemoryType == CONV, rmtfs_on
        dbi_on = [d for d in descs1 if d.Address <= 0xA6100000 and d.Address + d.Length >= 0xA7000000 and d.MemoryType == CONV]
        assert len(dbi_on) == 1, dbi_on

        # Case 4: When MPSS is NOT disabled, rmtfs MUST stay Reserv
        fdt4 = build_fdt(mem, demura_res, [], 0xAA000000, 0xAEB00000, mpss_disabled=False)
        descs4 = run_case(lib, fdt_addr, fdt4)
        rmtfs_off = [d for d in descs4 if d.Address == 0xCCD00000]
        assert len(rmtfs_off) == 1 and rmtfs_off[0].Length == 0x00280000 and rmtfs_off[0].MemoryType == RESERV, rmtfs_off

        # Case 5: SHENG_RECLAIM_ABL_FREE=0 rollback switch keeps both Demura and rmtfs Reserv
        with tempfile.TemporaryDirectory() as td_rb:
            lib_rb = compile_host(Path(td_rb), extra_cflags=('-DSHENG_RECLAIM_ABL_FREE=0',))
            descs_rb = run_case(lib_rb, fdt_addr, fdt3)
            demura_rb = [d for d in descs_rb if d.Address == 0xA3080000]
            rmtfs_rb = [d for d in descs_rb if d.Address == 0xCCD00000]
            assert len(demura_rb) == 1 and demura_rb[0].Length == 0x02500000 and demura_rb[0].MemoryType == RESERV, demura_rb
            assert len(rmtfs_rb) == 1 and rmtfs_rb[0].Length == 0x00280000 and rmtfs_rb[0].MemoryType == RESERV, rmtfs_rb
            dbi_rb = [d for d in descs_rb if d.Address == 0xA6100000 and d.Length == 0x00F00000 and d.ResourceType == 0]
            assert len(dbi_rb) == 0 or dbi_rb[0].HobOption != ADD_MEM, dbi_rb

        # Case 6: Per-SKU static fallback & FDT safety cuts (8 GiB, 12 GiB, 16 GiB)
        for sku_label, cflags, exp_low_len, exp_high_len, exp_e7cb_type in [
            ('8gb', ('-DSHENG_8GB_MEMORY_MAP=1',), 0x3B300000, 0x140000000, CONV),
            ('12gb', ('-DSHENG_12GB_MEMORY_MAP=1',), 0x39D00000, 0x240000000, RESERV),
            ('16gb', ('-DSHENG_16GB_MEMORY_MAP=1',), 0x38700000, 0x340000000, RESERV),
        ]:
            with tempfile.TemporaryDirectory() as td_sku:
                lib_sku = compile_host(Path(td_sku), extra_cflags=cflags)
                out_fb = (Descriptor * 128)()
                cnt_fb = ctypes.c_uint8(0)
                assert lib_sku.run_fallback(out_fb, ctypes.byref(cnt_fb)) == 0
                fb = [out_fb[i] for i in range(cnt_fb.value)]
                b1l = [d for d in fb if d.Name.decode() == 'DRAM bank 1 low']
                b1h = [d for d in fb if d.Name.decode() == 'DRAM bank 1 high']
                e7cb = [d for d in fb if d.Name.decode() == 'DRAM gap 0xE7CB0000']
                hos3 = [d for d in fb if d.Name.decode() == 'HyperOS3 VM Reserved 0xF3800000']
                assert len(b1l) == 1 and b1l[0].Address == 0x880000000 and b1l[0].Length == exp_low_len, (sku_label, b1l)
                assert len(b1h) == 1 and b1h[0].Address == 0x8C0000000 and b1h[0].Length == exp_high_len, (sku_label, b1h)
                assert len(e7cb) == 1 and e7cb[0].MemoryType == exp_e7cb_type, (sku_label, e7cb)
                assert len(hos3) == 1 and hos3[0].Address == 0xF3800000 and hos3[0].Length == 0x0C000000 and hos3[0].MemoryType == RESERV, (sku_label, hos3)

                # Even if an ABL FDT over-reports bank 1 low to 0x8C0000000, the SKU ceiling clamps it safely.
                mem_over = [(0x80000000, 0x80000000), (0x880000000, 0x40000000), (0x8C0000000, exp_high_len)]
                fdt_over = build_fdt(mem_over, demura_res, [], 0xAA000000, 0xAEB00000, mpss_disabled=True, ddr_size=int(sku_label[:-2]))
                descs_over = run_case(lib_sku, fdt_addr, fdt_over)
                assert len(descs_over) < 128, (sku_label, len(descs_over))
                b1l_end = 0x880000000 + exp_low_len
                bad_b1l = [d for d in descs_over if d.MemoryType == CONV and d.Address < 0x8C0000000 and d.Address + d.Length > b1l_end]
                assert not bad_b1l, (sku_label, bad_b1l)
                bad_hos3 = [d for d in descs_over if d.MemoryType == CONV and d.Address < 0xFF800000 and d.Address + d.Length > 0xF3800000]
                assert not bad_hos3, (sku_label, bad_hos3)
                bad_d4d = [d for d in descs_over if d.MemoryType == CONV and d.Address < 0xD8000000 and d.Address + d.Length > 0xD4D00000]
                assert not bad_d4d, (sku_label, bad_d4d)
                if exp_e7cb_type == RESERV:
                    bad_e7cb = [d for d in descs_over if d.MemoryType == CONV and d.Address < 0xF3800000 and d.Address + d.Length > 0xE7CB0000]
                    assert not bad_e7cb, (sku_label, bad_e7cb)

        # Case 7: 12 GiB dynamic layout + high-bank /reserved-memory carveout stays Reserv
        with tempfile.TemporaryDirectory() as td_12:
            lib_12 = compile_host(Path(td_12), extra_cflags=('-DSHENG_12GB_MEMORY_MAP=1',))
            mem_12g = [(0x80000000, 0x80000000), (0x880000000, 0x39D00000), (0x8C0000000, 0x240000000)]
            high_carve_res = demura_res + [('high_carve@900000000', [(0x900000000, 0x01000000)], 'okay')]
            fdt_12g = build_fdt(mem_12g, high_carve_res, [], 0xAA000000, 0xAEB00000, mpss_disabled=True, ddr_size=12)
            fdt_12g_end = (fdt_addr + len(fdt_12g) + 0xFFF) & ~0xFFF
            descs_12g = run_case(lib_12, fdt_addr, fdt_12g)
            assert len(descs_12g) < 128, len(descs_12g)
            high_12g = sorted([(d.Address, d.Address + d.Length) for d in descs_12g if d.Address >= 0x880000000 and d.MemoryType == CONV])
            assert high_12g == [(0x880000000, 0x8B9D00000), (0x8C0000000, fdt_addr), (fdt_12g_end, 0x900000000), (0x901000000, 0xB00000000)], high_12g
            hc_overlap = [d for d in descs_12g if d.Address < 0x901000000 and d.Address + d.Length > 0x900000000]
            assert all(d.MemoryType == RESERV for d in hc_overlap), hc_overlap
            fdt_12g_res = [d for d in descs_12g if d.Address == fdt_addr and d.Address + d.Length == fdt_12g_end and d.MemoryType == RESERV]
            assert len(fdt_12g_res) == 1, fdt_12g_res

        # Case 8: 16 GiB dynamic layout clamps bank 1 low at 0x8B8700000 and exposes 13 GiB bank 1 high
        with tempfile.TemporaryDirectory() as td_16:
            lib_16 = compile_host(Path(td_16), extra_cflags=('-DSHENG_16GB_MEMORY_MAP=1',))
            mem_16g = [(0x80000000, 0x80000000), (0x880000000, 0x38700000), (0x8C0000000, 0x340000000)]
            fdt_16g = build_fdt(mem_16g, demura_res, [], 0xAA000000, 0xAEB00000, mpss_disabled=True, ddr_size=16)
            fdt_16g_end = (fdt_addr + len(fdt_16g) + 0xFFF) & ~0xFFF
            descs_16g = run_case(lib_16, fdt_addr, fdt_16g)
            assert len(descs_16g) < 128, len(descs_16g)
            high_16g = sorted([(d.Address, d.Address + d.Length) for d in descs_16g if d.Address >= 0x880000000 and d.MemoryType == CONV])
            assert high_16g == [(0x880000000, 0x8B8700000), (0x8C0000000, fdt_addr), (fdt_16g_end, 0xC00000000)], high_16g
            fdt_16g_res = [d for d in descs_16g if d.Address == fdt_addr and d.Address + d.Length == fdt_16g_end and d.MemoryType == RESERV]
            assert len(fdt_16g_res) == 1, fdt_16g_res

        print(f'PASS: ShengPrepareMemoryMap 8/12/16 GiB targets: count={len(descs1)}/128, '
              f'reclaimed={reclaimed_mib:.2f} MiB Conv, HyperOS3/SKU cuts + Inputs[0..1] + ABL reserved + UEFI FD + GOP strictly preserved')


if __name__ == '__main__':
    main()
