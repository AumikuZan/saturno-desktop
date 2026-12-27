cmake_minimum_required(VERSION 3.27)

project(dockfx
    DESCRIPTION "GPU-Accelerated Dock Open, Minimize, Restore & Stash Animations for Hyprland"
    VERSION 1.0
)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_NO_SYSTEM_FROM_IMPORTED ON)

set(SRC
    main.cpp
    DockAnimation.cpp
    DockFxRenderer.cpp
    DockFxPassElement.cpp
)

add_library(dockfx SHARED ${SRC})
target_compile_options(dockfx PRIVATE -fno-gnu-unique -O2 -Wno-narrowing -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers)

find_package(PkgConfig REQUIRED)
pkg_check_modules(deps REQUIRED IMPORTED_TARGET
    hyprland
    pixman-1
    libdrm
    glesv2
)

target_include_directories(dockfx BEFORE PRIVATE ${deps_INCLUDE_DIRS})

target_link_libraries(dockfx PRIVATE
    rt
    PkgConfig::deps
    -Wl,-rpath,/nix/store/n13h1pmiv6n05w0lkd7fbaywg1fc9b4p-hyprland-0.52.2/lib:/nix/store/1b3p7ka8pr3frki8qxa78y81nh9qvgkg-hyprutils-0.10.2-dev/lib:/usr/lib/x86_64-linux-gnu:/usr/local/lib
)

install(TARGETS dockfx)
