cmake_minimum_required(VERSION 3.27)

project(liquidglass
    DESCRIPTION "Liquid Glass 2.0 Physical Refraction & Frosted Glass Plugin for Hyprland"
    VERSION 0.1
)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_NO_SYSTEM_FROM_IMPORTED ON)

set(SRC
    main.cpp
    LiquidGlassRenderer.cpp
    LiquidGlassPassElement.cpp
)

add_library(liquidglass SHARED ${SRC})
target_compile_options(liquidglass PRIVATE -fno-gnu-unique -O2 -Wno-narrowing -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers)

find_package(PkgConfig REQUIRED)
pkg_check_modules(deps REQUIRED IMPORTED_TARGET
    hyprland
    pixman-1
    libdrm
    glesv2
)

target_include_directories(liquidglass BEFORE PRIVATE ${deps_INCLUDE_DIRS})

target_link_libraries(liquidglass PRIVATE
    rt
    PkgConfig::deps
    -Wl,-rpath,/nix/store/n13h1pmiv6n05w0lkd7fbaywg1fc9b4p-hyprland-0.52.2/lib:/nix/store/1b3p7ka8pr3frki8qxa78y81nh9qvgkg-hyprutils-0.10.2-dev/lib:/usr/lib/x86_64-linux-gnu:/usr/local/lib
)

install(TARGETS liquidglass)
