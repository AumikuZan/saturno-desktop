#!/usr/bin/env bash
# ==============================================================================
# clone_clean_system_to_ssd.sh
# Clona Turing OS (Ubuntu 26.04) limpio (sin datos personales, sin swapfile,
# conservando todas las apps, librerías, Nix, Snaps, Flatpaks y dotfiles de
# Hyprland/AGS) a un SSD externo UEFI listo para arrancar (systemd-boot) en
# cualquier PC o laptop.
#
# Modos de uso:
#   Clonación completa (formatea el disco destino):
#     sudo bash /home/tur/.config/ags/scripts/clone_clean_system_to_ssd.sh /dev/sda
#
#   Reparación rápida sobre un SSD ya clonado (sin formatear):
#     sudo bash /home/tur/.config/ags/scripts/clone_clean_system_to_ssd.sh --repair /dev/sda
# ==============================================================================

set -euo pipefail

REPAIR_MODE=0
if [[ "${1:-}" == "--repair" ]]; then
    REPAIR_MODE=1
    TARGET_DISK="${2:-/dev/sda}"
else
    TARGET_DISK="${1:-/dev/sda}"
fi

MNT="/mnt/turing_ssd_clone"
TARGET_USER="tur"
TARGET_UID="1000"
TARGET_GID="1000"

# Colores
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

info()  { echo -e "${CYAN}[INFO]${NC} $*"; }
ok()    { echo -e "${GREEN}[OK]${NC} $*"; }
warn()  { echo -e "${YELLOW}[AVISO]${NC} $*"; }
die()   { echo -e "${RED}[ERROR]${NC} $*" >&2; exit 1; }

# 1. Verificar root
if [[ "${EUID}" -ne 0 ]]; then
    if [[ "${REPAIR_MODE}" -eq 1 ]]; then
        die "Debes ejecutar este script con sudo: sudo bash $0 --repair ${TARGET_DISK}"
    else
        die "Debes ejecutar este script con sudo: sudo bash $0 ${TARGET_DISK}"
    fi
fi

# 2. Localizar herramientas (incluyendo rsync en nix-profile si no está en PATH de root)
RSYNC_BIN="$(command -v rsync || true)"
if [[ -z "${RSYNC_BIN}" && -x "/home/${TARGET_USER}/.nix-profile/bin/rsync" ]]; then
    RSYNC_BIN="/home/${TARGET_USER}/.nix-profile/bin/rsync"
fi
[[ -n "${RSYNC_BIN}" ]] || die "No se encontró 'rsync'. Instálalo con: sudo apt install rsync"

for tool in sgdisk wipefs partprobe mkfs.vfat mkfs.ext4 blkid bootctl lsblk findmnt dracut lsinitrd; do
    command -v "${tool}" >/dev/null 2>&1 || die "Falta la herramienta requerida: ${tool}"
done

# 3. Verificaciones de seguridad sobre el disco destino
[[ -b "${TARGET_DISK}" ]] || die "El dispositivo ${TARGET_DISK} no existe o no es un disco de bloques."

ROOT_SRC="$(findmnt -n -o SOURCE /)"
ROOT_DISK="/dev/$(lsblk -no PKNAME "${ROOT_SRC}" | head -n1)"
if [[ "${TARGET_DISK}" == "${ROOT_DISK}" ]]; then
    die "¡PELIGRO! ${TARGET_DISK} es el disco del sistema actual (${ROOT_SRC}). Abortando."
fi

# Detectar nombres de particiones (sda1/sda2 o nvme0n1p1/p2)
if [[ "${TARGET_DISK}" =~ [0-9]$ ]]; then
    PART_EFI="${TARGET_DISK}p1"
    PART_ROOT="${TARGET_DISK}p2"
else
    PART_EFI="${TARGET_DISK}1"
    PART_ROOT="${TARGET_DISK}2"
fi

DISK_TRAN="$(lsblk -dn -o TRAN "${TARGET_DISK}" 2>/dev/null || echo 'desconocido')"
DISK_SIZE="$(lsblk -dn -o SIZE "${TARGET_DISK}" 2>/dev/null || echo 'desconocido')"
DISK_MODEL="$(lsblk -dn -o MODEL "${TARGET_DISK}" 2>/dev/null || echo 'desconocido')"

echo ""
echo "=================================================================="
if [[ "${REPAIR_MODE}" -eq 1 ]]; then
    echo "  REPARACIÓN RÁPIDA DE SSD TURING OS (SIN FORMATEAR)"
else
    echo "  CLONACIÓN LIMPIA DE TURING OS (Ubuntu 26.04) A SSD EXTERNO"
fi
echo "=================================================================="
echo "  Disco destino : ${TARGET_DISK}"
echo "  Tamaño        : ${DISK_SIZE}"
echo "  Transporte    : ${DISK_TRAN}"
echo "  Modelo        : ${DISK_MODEL}"
echo "  Swapfile      : NO (máximo espacio libre)"
echo "  /home/${TARGET_USER}     : Solo entorno gráfico (Hyprland, AGS, dotfiles, Nix)"
echo "=================================================================="
lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINT,MODEL "${TARGET_DISK}"
echo ""

if [[ "${REPAIR_MODE}" -eq 0 ]]; then
    warn "SE BORRARÁN TODOS LOS DATOS Y PARTICIONES EN ${TARGET_DISK}."
    read -r -p "Escribe exactamente 'BORRAR' para continuar: " CONFIRM
    [[ "${CONFIRM}" == "BORRAR" ]] || die "Operación cancelada por el usuario."
fi

# Funciones auxiliares de montaje/desmontaje
mount_chroot_binds() {
    mkdir -p "${MNT}"/{dev/pts,proc,sys,run}
    mount --bind /dev "${MNT}/dev"
    mount --bind /dev/pts "${MNT}/dev/pts"
    mount -t proc proc "${MNT}/proc"
    mount -t sysfs sysfs "${MNT}/sys"
    mount --bind /run "${MNT}/run"
}

unmount_chroot_binds() {
    local sub
    for sub in run sys proc dev/pts dev; do
        if mountpoint -q "${MNT}/${sub}" 2>/dev/null; then
            umount "${MNT}/${sub}" 2>/dev/null || umount -lf "${MNT}/${sub}" 2>/dev/null || true
        fi
    done
}

# Limpieza automática al salir (éxito o error)
cleanup() {
    set +e
    sync
    unmount_chroot_binds
    if mountpoint -q "${MNT}/boot/efi" 2>/dev/null; then
        umount "${MNT}/boot/efi" 2>/dev/null || umount -lf "${MNT}/boot/efi" 2>/dev/null || true
    fi
    if mountpoint -q "${MNT}" 2>/dev/null; then
        umount "${MNT}" 2>/dev/null || umount -lf "${MNT}" 2>/dev/null || true
    fi
    rmdir "${MNT}" 2>/dev/null || true
}
trap cleanup EXIT

unmount_target_partitions() {
    info "Desmontando particiones activas de ${TARGET_DISK}..."
    while read -r mp; do
        [[ -n "${mp}" ]] && { umount "${mp}" 2>/dev/null || umount -f "${mp}" 2>/dev/null || true; }
    done < <(lsblk -ln -o MOUNTPOINT "${TARGET_DISK}" | awk 'NF' | sort -r)
}

SRC_HOME="/home/${TARGET_USER}"
DST_HOME="${MNT}/home/${TARGET_USER}"

sync_user_config() {
    if [[ -d "${SRC_HOME}/.config" ]]; then
        "${RSYNC_BIN}" -aAXH --numeric-ids \
            --exclude='/google-chrome/' \
            --exclude='/chromium/' \
            --exclude='/BraveSoftware/' \
            --exclude='/Code/' \
            --exclude='/antigravity/' \
            --exclude='/gemini_history.json' \
            --exclude='/penguins-eggs/' \
            --exclude='/session/' \
            --exclude='/trashrc' \
            --exclude='/baloofileinformationrc' \
            --exclude='/kactivitymanagerdrc' \
            "${SRC_HOME}/.config/" "${DST_HOME}/.config/"
    fi
}

sync_user_local() {
    if [[ -d "${SRC_HOME}/.local" ]]; then
        "${RSYNC_BIN}" -aAXH --numeric-ids \
            --exclude='/share/Trash/' \
            --exclude='/share/keyrings/' \
            --exclude='/share/pki/' \
            --exclude='/share/recently-used.xbel' \
            --exclude='/share/baloo/' \
            --exclude='/share/kactivitymanagerd/' \
            --exclude='/share/fish/fish_history' \
            --exclude='/share/nano/' \
            --exclude='/share/remoteview/' \
            --exclude='/state/bash/' \
            --exclude='/state/lesshst' \
            --exclude='/state/wireplumber/' \
            "${SRC_HOME}/.local/" "${DST_HOME}/.local/"
    fi
}

sync_hyprbars() {
    if [[ -f "${SRC_HOME}/hyprbars-custom/build/libhyprbars.so" ]]; then
        mkdir -p "${DST_HOME}/hyprbars-custom/build"
        cp -f "${SRC_HOME}/hyprbars-custom/build/libhyprbars.so" "${DST_HOME}/hyprbars-custom/build/libhyprbars.so"
    fi
}

clean_network_and_identity() {
    info "Limpiando credenciales de red, machine-id, logs y claves SSH del sistema clonado..."
    rm -f "${MNT}/etc/NetworkManager/system-connections/"* 2>/dev/null || true
    rm -f "${MNT}/etc/netplan/90-NM-"*.yaml 2>/dev/null || true
    rm -f "${MNT}/etc/ssh/ssh_host_"* 2>/dev/null || true
    : > "${MNT}/etc/machine-id"
    if [[ -f "${MNT}/var/lib/dbus/machine-id" && ! -L "${MNT}/var/lib/dbus/machine-id" ]]; then
        rm -f "${MNT}/var/lib/dbus/machine-id"
    fi
    rm -rf "${MNT}/var/log/journal/"* 2>/dev/null || true
    mkdir -p "${MNT}/var/log/journal"
}

write_fstab_and_boot_entries() {
    info "Actualizando /etc/fstab y entradas de systemd-boot..."
    cat > "${MNT}/etc/fstab" <<EOF
# /etc/fstab: generado para el SSD clonado de Turing OS
/dev/disk/by-uuid/${ROOT_UUID} / ext4 defaults,noatime 0 1
/dev/disk/by-uuid/${EFI_UUID} /boot/efi vfat defaults,umask=0077 0 2
EOF

    if [[ "${REPAIR_MODE}" -eq 0 ]] || [[ ! -f "${MNT}/boot/efi/EFI/systemd/systemd-bootx64.efi" ]]; then
        info "Instalando systemd-boot (UEFI portable) en ${PART_EFI}..."
        bootctl --esp-path="${MNT}/boot/efi" --no-variables install
    fi

    mkdir -p "${MNT}/boot/efi/loader/entries"

    cat > "${MNT}/boot/efi/loader/loader.conf" <<EOF
default      turing.conf
timeout      3
console-mode max
editor       yes
EOF

    cat > "${MNT}/boot/efi/loader/entries/turing.conf" <<EOF
title   Turing OS (Ubuntu 26.04)
linux   /EFI/turing/vmlinuz
initrd  /EFI/turing/initrd.img
options root=UUID=${ROOT_UUID} rw quiet splash bgrt_disable loglevel=3 vt.global_cursor_default=0 systemd.show_status=false
EOF

    if [[ -f "${MNT}/boot/efi/EFI/turing/vmlinuz.old" ]]; then
        cat > "${MNT}/boot/efi/loader/entries/turing-fallback.conf" <<EOF
title   Turing OS (Kernel anterior de respaldo)
linux   /EFI/turing/vmlinuz.old
initrd  /EFI/turing/initrd.old.img
options root=UUID=${ROOT_UUID} rw quiet splash bgrt_disable loglevel=3 vt.global_cursor_default=0 systemd.show_status=false
EOF
    fi

    ok "fstab y systemd-boot configurados con ROOT_UUID=${ROOT_UUID}."
}

resolve_kver() {
    local link_path="$1"
    local target
    target="$(readlink "${link_path}" 2>/dev/null || basename "${link_path}")"
    basename "${target}" | sed 's/^vmlinuz-//'
}

build_portable_initrd() {
    local kver kver_old
    info "Configurando dracut en modo portable (sin hostonly ni UUIDs fijos)..."
    mkdir -p "${MNT}/etc/dracut.conf.d"
    cat > "${MNT}/etc/dracut.conf.d/99-portable-ssd.conf" <<'EOF'
# Portable UEFI SSD configuration: boot on any PC/laptop without host UUIDs
hostonly="no"
hostonly_cmdline="no"
compress="zstd"
add_drivers+=" usb-storage uas nvme nvme-core vmd ahci "
EOF

    kver="$(resolve_kver "${MNT}/boot/vmlinuz")"
    [[ -n "${kver}" && -d "${MNT}/lib/modules/${kver}" ]] || \
        die "No se encontró el kernel/módulos para '${kver}' en ${MNT}."

    mount_chroot_binds
    info "Generando initramfs portable para kernel ${kver} (puede tardar ~20-40s)..."
    chroot "${MNT}" dracut --force --no-hostonly --no-hostonly-cmdline --no-hostonly-default-device --zstd \
        --add-drivers "usb-storage uas nvme nvme-core vmd ahci" \
        "/boot/initrd.img-${kver}" "${kver}"

    if [[ -e "${MNT}/boot/vmlinuz.old" ]]; then
        kver_old="$(resolve_kver "${MNT}/boot/vmlinuz.old")"
        if [[ -n "${kver_old}" && "${kver_old}" != "${kver}" && -d "${MNT}/lib/modules/${kver_old}" ]]; then
            if [[ ! -f "${MNT}/boot/initrd.img-${kver_old}" ]] || \
               lsinitrd "${MNT}/boot/initrd.img-${kver_old}" 2>/dev/null | grep -qE 'FB2A-FAE5|72d31585|devexists-'; then
                info "Regenerando initramfs portable de respaldo para kernel ${kver_old}..."
                chroot "${MNT}" dracut --force --no-hostonly --no-hostonly-cmdline --no-hostonly-default-device --zstd \
                    --add-drivers "usb-storage uas nvme nvme-core vmd ahci" \
                    "/boot/initrd.img-${kver_old}" "${kver_old}"
            fi
        fi
    fi
    unmount_chroot_binds

    mkdir -p "${MNT}/boot/efi/EFI/turing"
    cp -Lf "${MNT}/boot/vmlinuz" "${MNT}/boot/efi/EFI/turing/vmlinuz"
    cp -Lf "${MNT}/boot/initrd.img" "${MNT}/boot/efi/EFI/turing/initrd.img"

    if [[ -e "${MNT}/boot/vmlinuz.old" && -e "${MNT}/boot/initrd.img.old" ]]; then
        cp -Lf "${MNT}/boot/vmlinuz.old" "${MNT}/boot/efi/EFI/turing/vmlinuz.old"
        cp -Lf "${MNT}/boot/initrd.img.old" "${MNT}/boot/efi/EFI/turing/initrd.old.img"
    fi

    ok "Kernel e initramfs portable actualizados en /EFI/turing/."
}

verify_cloned_ssd() {
    local initrd_listing mod
    info "Verificando integridad del SSD clonado..."

    [[ -f "${DST_HOME}/.config/ags/modules/session/main.js" ]] || \
        die "Falta ${DST_HOME}/.config/ags/modules/session/main.js — AGS no arrancaría."

    [[ -f "${MNT}/boot/efi/EFI/turing/initrd.img" ]] || \
        die "No existe ${MNT}/boot/efi/EFI/turing/initrd.img."

    initrd_listing="$(lsinitrd "${MNT}/boot/efi/EFI/turing/initrd.img")"

    if printf '%s\n' "${initrd_listing}" | grep -qE 'FB2A-FAE5|72d31585|devexists-'; then
        die "El initrd generado aún contiene referencias hostonly (FB2A-FAE5 / 72d31585 / devexists-)."
    fi

    for mod in usb-storage uas nvme vmd; do
        if ! printf '%s\n' "${initrd_listing}" | grep -qE "(^|/)${mod}\.ko"; then
            die "Falta el módulo crítico '${mod}' en ${MNT}/boot/efi/EFI/turing/initrd.img."
        fi
    done

    ok "Verificación superada: AGS completo y initrd portable sin UUIDs del host (incluye usb-storage, uas, nvme, vmd)."
}

# ==============================================================================
# EJECUCIÓN PRINCIPAL
# ==============================================================================

unmount_target_partitions

if [[ "${REPAIR_MODE}" -eq 1 ]]; then
    [[ -b "${PART_EFI}" && -b "${PART_ROOT}" ]] || \
        die "No se encontraron las particiones esperadas (${PART_EFI}, ${PART_ROOT}) para reparar."

    EFI_UUID="$(blkid -s UUID -o value "${PART_EFI}")"
    ROOT_UUID="$(blkid -s UUID -o value "${PART_ROOT}")"
    [[ -n "${EFI_UUID}" && -n "${ROOT_UUID}" ]] || die "No se pudieron leer los UUIDs de ${PART_EFI} / ${PART_ROOT}."

    mkdir -p "${MNT}"
    mount "${PART_ROOT}" "${MNT}"
    mkdir -p "${MNT}/boot/efi"
    mount -o umask=0077 "${PART_EFI}" "${MNT}/boot/efi"

    [[ -d "${MNT}/etc" && -d "${MNT}/boot" ]] || \
        die "${PART_ROOT} no parece contener un sistema Linux clonado válido."

    info "Reparando /home/${TARGET_USER} (restaurando ags/modules/session, hyprbars y limpiando cachés de prueba)..."
    mkdir -p "${DST_HOME}"
    chmod 750 "${DST_HOME}"
    rm -rf "${DST_HOME}/.cache/"* "${DST_HOME}/.cache/".[!.]* "${DST_HOME}/.cache/"..?* 2>/dev/null || true
    rm -f "${DST_HOME}/.local/share/fish/fish_history" 2>/dev/null || true
    rm -rf "${DST_HOME}/.config/session" 2>/dev/null || true

    sync_user_config
    sync_user_local
    sync_hyprbars

    mkdir -p "${DST_HOME}"/{Desktop,Documents,Downloads,Music,Pictures,Videos,.cache}
    chown -R "${TARGET_UID}:${TARGET_GID}" "${DST_HOME}"
    ok "/home/${TARGET_USER} reparado."
else
    # Particionar GPT (1 GB EFI + resto ext4)
    info "Borrando tabla de particiones y creando GPT en ${TARGET_DISK}..."
    wipefs -a "${TARGET_DISK}" >/dev/null
    sgdisk --zap-all "${TARGET_DISK}" >/dev/null
    sgdisk -n 1:0:+1024M -t 1:ef00 -c 1:"EFI" "${TARGET_DISK}" >/dev/null
    sgdisk -n 2:0:0      -t 2:8300 -c 2:"TURING_ROOT" "${TARGET_DISK}" >/dev/null
    partprobe "${TARGET_DISK}"
    udevadm settle

    [[ -b "${PART_EFI}" && -b "${PART_ROOT}" ]] || \
        die "No se detectaron las nuevas particiones (${PART_EFI}, ${PART_ROOT})."

    # Formatear particiones
    info "Formateando ${PART_EFI} (FAT32) y ${PART_ROOT} (ext4)..."
    mkfs.vfat -F 32 -n EFI "${PART_EFI}" >/dev/null
    mkfs.ext4 -F -L TURING_ROOT "${PART_ROOT}" >/dev/null

    EFI_UUID="$(blkid -s UUID -o value "${PART_EFI}")"
    ROOT_UUID="$(blkid -s UUID -o value "${PART_ROOT}")"
    ok "Particiones creadas: EFI=${EFI_UUID} | ROOT=${ROOT_UUID}"

    # Montar destino
    mkdir -p "${MNT}"
    mount "${PART_ROOT}" "${MNT}"
    mkdir -p "${MNT}/boot/efi"
    mount -o umask=0077 "${PART_EFI}" "${MNT}/boot/efi"

    # Clonar sistema base (/ sin datos personales, sin swap, sin cachés ni logs)
    info "Clonando el sistema base (librerías, apps, /usr, /var, /opt, /nix, /etc, /boot)..."
    info "Esto puede tardar varios minutos según la velocidad del SSD USB..."

    "${RSYNC_BIN}" -aAXH --numeric-ids --info=progress2 \
        --exclude='/dev/*' \
        --exclude='/proc/*' \
        --exclude='/sys/*' \
        --exclude='/tmp/*' \
        --exclude='/run/*' \
        --exclude='/mnt/*' \
        --exclude='/media/*' \
        --exclude='/cdrom/*' \
        --exclude='/lost+found' \
        --exclude='/boot/efi/*' \
        --exclude='/swap.img' \
        --exclude='/home/*' \
        --exclude='/root/.cache/*' \
        --exclude='/root/.bash_history' \
        --exclude='/root/.ssh/*' \
        --exclude='/var/tmp/*' \
        --exclude='/var/cache/apt/archives/*.deb' \
        --exclude='/var/cache/apt/archives/partial/*' \
        --exclude='/var/log/*' \
        --exclude='/var/crash/*' \
        --exclude='/var/lib/systemd/coredump/*' \
        --exclude='/var/spool/cups/*' \
        / "${MNT}/"

    ok "Sistema base clonado."

    # Asegurar directorios virtuales y permisos
    mkdir -p "${MNT}"/{dev,proc,sys,tmp,run,mnt,media,boot/efi,home,var/log/journal}
    chmod 1777 "${MNT}/tmp"

    # Clonar /home/tur limpio (solo dotfiles de escritorio, Hyprland, AGS y Nix)
    info "Configurando /home/${TARGET_USER} limpio (solo Hyprland, AGS, dotfiles y perfil Nix)..."
    mkdir -p "${DST_HOME}"
    chmod 750 "${DST_HOME}"

    for item in \
        .bashrc \
        .bash_profile \
        .bash_logout \
        .profile \
        .hushlogin \
        .nix-channels \
        .nix-defexpr \
        .nix-profile \
        .end4-dots \
        Wallpapers
    do
        if [[ -e "${SRC_HOME}/${item}" || -L "${SRC_HOME}/${item}" ]]; then
            "${RSYNC_BIN}" -aAXH --numeric-ids "${SRC_HOME}/${item}" "${DST_HOME}/"
        fi
    done

    sync_user_config
    sync_user_local
    sync_hyprbars

    mkdir -p "${DST_HOME}"/{Desktop,Documents,Downloads,Music,Pictures,Videos,.cache}
    chown -R "${TARGET_UID}:${TARGET_GID}" "${DST_HOME}"
    ok "/home/${TARGET_USER} limpio configurado."
fi

clean_network_and_identity
build_portable_initrd
write_fstab_and_boot_entries
verify_cloned_ssd

echo ""
info "Espacio utilizado en el SSD clonado:"
df -h "${MNT}" "${MNT}/boot/efi"

info "Sincronizando escritura en disco (sync)..."
sync

echo ""
if [[ "${REPAIR_MODE}" -eq 1 ]]; then
    ok "¡REPARACIÓN COMPLETADA CON ÉXITO!"
else
    ok "¡CLONACIÓN COMPLETADA CON ÉXITO!"
fi
echo "  Ya puedes reiniciar y arrancar desde el SSD USB tanto en este equipo como en la Lenovo 13IRU8."
