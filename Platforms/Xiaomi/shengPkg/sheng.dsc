##
#  Copyright (c) 2011 - 2022, ARM Limited. All rights reserved.
#  Copyright (c) 2014, Linaro Limited. All rights reserved.
#  Copyright (c) 2015 - 2020, Intel Corporation. All rights reserved.
#  Copyright (c) 2018, Bingxing Wang. All rights reserved.
#  Copyright (c) Microsoft Corporation.
#
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

################################################################################
#
# Defines Section - statements that will be processed to create a Makefile.
#
################################################################################
[Defines]
  PLATFORM_NAME                  = sheng
  PLATFORM_GUID                  = A8854916-202A-456E-A74B-FF22ECB1FCF9
  PLATFORM_VERSION               = 0.1
  DSC_SPECIFICATION              = 0x00010005
  OUTPUT_DIRECTORY               = Build/shengPkg
  SUPPORTED_ARCHITECTURES        = AARCH64
  BUILD_TARGETS                  = RELEASE|DEBUG
  SKUID_IDENTIFIER               = DEFAULT
  FLASH_DEFINITION               = shengPkg/sheng.fdf
  USE_CUSTOM_DISPLAY_DRIVER      = 0

  #
  # 0 = Mu drivers only. The previous stage's display keeps scanning out, so
  #     the boot manager is visible without any vendor hardware driver.
  # 1 = also load the stock vendor hardware drivers (SMEM, clocks, RPMh, UFS,
  #     USB, charger, ...). Their initialization currently blanks the panel.
  #
  SHENG_VENDOR_HW                = 0
!ifndef SHENG_BOOT_GUARD
  DEFINE SHENG_BOOT_GUARD         = 0
!endif
!ifndef SHENG_RAM_GB
  DEFINE SHENG_RAM_GB             = 8
!endif

  #
  # 0 = SM8550-AB
  # 1 = SM8550-AC
  #
  SOC_TYPE                       = 0

!include KailuaPkg/KailuaPkg.dsc.inc

!if ($(USE_CUSTOM_DISPLAY_DRIVER) == 1) && ($(SHENG_VENDOR_HW) == 0)
  !error The stock DisplayDxe chain needs SHENG_VENDOR_HW = 1
!endif

[PcdsFixedAtBuild]
  #
  # DDR Memory
  #
  gArmTokenSpaceGuid.PcdSystemMemoryBase|0x80000000

  #
  # UEFI Stack
  #
  gArmPlatformTokenSpaceGuid.PcdCPUCoresStackBase|0xA760D000
  gArmPlatformTokenSpaceGuid.PcdCPUCorePrimaryStackSize|0x40000

  #
  # SMBIOS
  #
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemManufacturer|"Xiaomi"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemModel|"sheng"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemRetailModel|"sheng"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemRetailSku|"sheng"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemBoardModel|"sheng"

  #
  # Simple Frame Buffer
  #
  # Active size from the stock N81A panel XML (HorizontalActive 3048,
  # VerticalActive 2032). Without these the DEBUG frame-buffer log draws
  # nothing after SEC clears "Display Reserved", leaving a black screen.
  # ABL's scan-out stride is assumed equal to the width; unverified.
  #
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferWidth|3048
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferHeight|2032
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferColorDepth|32
  # Scale 3 gives 56 lines. The log wraps, so the screen always shows the
  # newest lines; the platform debug level is left unchanged.
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferFontScale|3
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferDelay|0


  #
  # Platform PEI
  #
  gQcomPkgTokenSpaceGuid.PcdPlatformType|"LA"
!if $(SHENG_VENDOR_HW) == 0
  # Intermittent stall right after "MMU: enabled" (int-103 photos): PlatformPeim scanned the stock UEFI's leftover FD window and
  # called into its scheduler protocol. Without the stock vendor drivers nothing reads those HOBs.
  gQcomPkgTokenSpaceGuid.PcdBuildXblHobs|FALSE
!endif

[LibraryClasses]
!if $(SHENG_BOOT_GUARD) == 1
  PlatformSecLib|shengPkg/Library/ShengPlatformSecLib/ShengPlatformSecLib.inf
!endif
  #
  # Memory Libraries
  #
  MemoryMapLib|shengPkg/Library/MemoryMapLib/MemoryMapLib.inf
!if $(SHENG_VENDOR_HW) == 0
!if $(SHENG_BOOT_GUARD) == 0
  PlatformSecLib|shengPkg/Library/PlatformSecLib/PlatformSecLib.inf
!endif
!endif

  #
  # QCOM Libraries
  #
  ConfigurationMapLib|shengPkg/Library/ConfigurationMapLib/ConfigurationMapLib.inf

[Components]
!if $(SHENG_BOOT_GUARD) == 1
  shengPkg/Drivers/ShengBootGuardDxe/ShengBootGuardDxe.inf
!endif
  #
  # ACPI Tables
  #
  UniXNUPkg/Application/UniXNU/UniXNU.inf
  UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.inf
  shengPkg/Drivers/ShengDisplayDepexDxe/ShengDisplayDepexDxe.inf
  shengPkg/Drivers/ShengGopLogDxe/ShengGopLogDxe.inf
  shengPkg/Drivers/ShengBootMemoryDxe/ShengBootMemoryDxe.inf
  UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf
  shengPkg/Drivers/ShengKeyInputDxe/ShengKeyInputDxe.inf
  DarwinBootPkg/Driver/DarwinBoot.inf

[LibraryClasses]
  UniXNULib|UniXNUPkg/Library/UniXNULib/UniXNULib.inf
  FdtLib|MdePkg/Library/BaseFdtLib/BaseFdtLib.inf

[BuildOptions]
!if $(SHENG_RAM_GB) == 16
  *_*_AARCH64_CC_FLAGS = -DSHENG_16GB_MEMORY_MAP=1
!elseif $(SHENG_RAM_GB) == 12
  *_*_AARCH64_CC_FLAGS = -DSHENG_12GB_MEMORY_MAP=1
!elseif $(SHENG_RAM_GB) == 8
  *_*_AARCH64_CC_FLAGS = -DSHENG_8GB_MEMORY_MAP=1
!else
  !error SHENG_RAM_GB must be 8, 12, or 16
!endif
