#!/usr/bin/env python3
"""
compile_css.py
Compilador modular de estilos para AGS (Material / Hyprland).
Distribuye los estilos en módulos CSS independientes en lugar de un único monolito.
Paralelizado con ThreadPoolExecutor, libre de colisiones Sass y conforme a GTK3 CSS.
"""

import os
import sys
import re
import fcntl
import shutil
import tempfile
import subprocess
import concurrent.futures

MODULES = {
    'base': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'lib_classes', 'common'],
    'bar': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'bar', 'turbobattery'],
    'dock': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'appdock', 'dock'],
    'editmode': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'editmode'],
    'sidebars': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'sidebars'],
    'notifications': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'notifications'],
    'osd': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'osd'],
    'overview': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'overview'],
    'osk': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'osk'],
    'session': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'session'],
    'cheatsheet': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'cheatsheet'],
    'desktopbackground': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'desktopbackground'],
    'music': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'music', 'liquidglass'],
    'sekaipop': ['material', 'colors', 'lib_mixins', 'lib_mixins_overrides', 'sekaipop'],
}

ILLEGAL_PATTERN = re.compile(r'^\s*(line-height\s*:|@charset\b)')

def clean_gtk_css(css_text: str) -> str:
    """Elimina propiedades no soportadas por el motor GTK3 CSS."""
    lines = [line for line in css_text.splitlines() if not ILLEGAL_PATTERN.match(line)]
    return '\n'.join(lines) + '\n'

def compute_latest_input_mtime(scss_dir: str, state_dir: str) -> float:
    """Calcula el mtime más reciente entre todos los parciales SCSS de config y state."""
    latest = 0.0
    if os.path.isdir(scss_dir):
        for root, dirs, files in os.walk(scss_dir):
            dirs[:] = [d for d in dirs if d != 'fallback']
            for fname in files:
                if fname.endswith('.scss'):
                    try:
                        mt = os.path.getmtime(os.path.join(root, fname))
                        if mt > latest:
                            latest = mt
                    except OSError:
                        pass
    if os.path.isdir(state_dir):
        for fname in os.listdir(state_dir):
            if fname.endswith('.scss'):
                try:
                    mt = os.path.getmtime(os.path.join(state_dir, fname))
                    if mt > latest:
                        latest = mt
                except OSError:
                    pass
    return latest


def is_cache_up_to_date(out_dir: str, latest_input_mtime: float) -> bool:
    """Devuelve True si style.css y todos los módulos CSS existen y son más recientes que los SCSS."""
    if latest_input_mtime <= 0.0:
        return False
    required = [os.path.join(out_dir, 'style.css')] + [
        os.path.join(out_dir, f'{name}.css') for name in MODULES.keys()
    ]
    for path in required:
        try:
            if os.path.getmtime(path) < latest_input_mtime:
                return False
        except OSError:
            return False
    return True


def _atomic_write_text(path: str, content: str) -> None:
    parent = os.path.dirname(path) or '.'
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=f'.{os.path.basename(path)}.', suffix='.tmp', dir=parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def write_compiled_module(name, compiled_css_path, out_dir, fallback_dir, update_fallback=False):
    with open(compiled_css_path, encoding='utf-8') as f:
        content = f.read()
    clean_css = clean_gtk_css(content)
    try:
        _atomic_write_text(os.path.join(out_dir, f'{name}.css'), clean_css)
    except OSError as e:
        return False, name, f"Cannot write to {out_dir}: {e}"

    if update_fallback:
        try:
            _atomic_write_text(os.path.join(fallback_dir, f'{name}.css'), clean_css)
        except OSError:
            pass
    return True, name, None


def compile_single_module(name, imports, entries_dir, build_out_dir, inc_paths, out_dir, fallback_dir, update_fallback=False):
    entry_path = os.path.join(entries_dir, f'entry_{name}.scss')
    css_path = os.path.join(build_out_dir, f'{name}.css')
    scss_content = '\n'.join([f"@import '{i}';" for i in imports]) + '\n'

    with open(entry_path, 'w') as f:
        f.write(scss_content)

    # Invocar sass con --quiet para silenciar avisos repetitivos de deprecación y evitar contención de buffers
    cmd = ['sass', '--no-charset', '--quiet'] + inc_paths + [entry_path, css_path]
    res = subprocess.run(cmd, capture_output=True, text=True)

    if res.returncode == 0:
        return write_compiled_module(name, css_path, out_dir, fallback_dir, update_fallback)
    else:
        err_msg = res.stderr.strip()
        # Si falla la compilación Sass, recuperar usando el fallback precompilado si existe
        src_fb = os.path.join(fallback_dir, f'{name}.css')
        if os.path.exists(src_fb) and os.path.abspath(out_dir) != os.path.abspath(fallback_dir):
            try:
                shutil.copyfile(src_fb, os.path.join(out_dir, f'{name}.css'))
            except OSError:
                pass
        return False, name, err_msg


def main():
    home = os.path.expanduser('~')
    config_dir = f'{home}/.config/ags'
    state_home = os.environ.get('XDG_STATE_HOME', f'{home}/.local/state')
    state_dir = f'{state_home}/ags/scss'
    fallback_dir = f'{config_dir}/scss/fallback'

    # Procesar argumentos CLI
    raw_args = sys.argv[1:]
    update_fallback = '--update-fallback' in raw_args
    force = '--force' in raw_args
    positional_args = [arg for arg in raw_args if not arg.startswith('--')]

    # Destino: primer argumento posicional o por defecto ~/.cache/ags/user/generated
    out_dir = positional_args[0] if positional_args else f'{home}/.cache/ags/user/generated'
    os.makedirs(out_dir, exist_ok=True)

    # Serializar compilaciones concurrentes para evitar CSS truncado o paletas cruzadas
    runtime_dir = os.environ.get('XDG_RUNTIME_DIR', '/tmp')
    lock_path = os.path.join(runtime_dir, f'turing-compile-css-{os.getuid()}.lock')
    lock_fh = open(lock_path, 'w')
    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
    try:
        return _run_compile(config_dir, state_dir, fallback_dir, out_dir, force, update_fallback)
    finally:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        lock_fh.close()


def _run_compile(config_dir, state_dir, fallback_dir, out_dir, force, update_fallback):

    # Asegurar que existan los archivos de estado stub para evitar fallos de Dart Sass
    # en arranques limpios o cuando no hay reproductores de música activos
    os.makedirs(state_dir, exist_ok=True)
    material_path = os.path.join(state_dir, '_material.scss')
    if not os.path.exists(material_path):
        fb_mat = os.path.join(fallback_dir, '_material.scss')
        if os.path.exists(fb_mat):
            try:
                shutil.copyfile(fb_mat, material_path)
            except OSError:
                pass

    stub_files = {
        '_musicmaterial.scss': '/* Stub musicmaterial */\n',
        '_musicwal.scss': '/* Stub musicwal */\n',
        '_lib_mixins_overrides.scss': "@mixin symbolic-icon {\n    -gtk-icon-theme: 'Adwaita';\n}\n",
    }
    for stub_name, stub_content in stub_files.items():
        stub_path = os.path.join(state_dir, stub_name)
        if not os.path.exists(stub_path):
            try:
                with open(stub_path, 'w') as f:
                    f.write(stub_content)
            except OSError:
                pass

    if not force and not update_fallback:
        latest_mtime = compute_latest_input_mtime(f'{config_dir}/scss', state_dir)
        if is_cache_up_to_date(out_dir, latest_mtime):
            print("[compile_css] Cache up-to-date, skipping Sass compilation.")
            return 0

    # Excluir fallback_dir de los paths de inclusión para evitar importar archivos CSS obsoletos
    inc_paths = [
        '-I', state_dir,
        '-I', f'{config_dir}/scss',
    ]

    max_workers = min(len(MODULES), os.cpu_count() or 4)
    all_success = True

    # Usar un directorio temporal con ámbito de proceso (PID-scoped) para aislamiento concurrente absoluto.
    # Se destruye automáticamente al salir del contexto sin dejar artefactos huérfanos en /tmp.
    with tempfile.TemporaryDirectory(prefix=f'ags_modular_build_{os.getpid()}_') as tmp_dir:
        entries_dir = os.path.join(tmp_dir, 'entries')
        build_out_dir = os.path.join(tmp_dir, 'out')
        os.makedirs(entries_dir, exist_ok=True)
        os.makedirs(build_out_dir, exist_ok=True)

        batch_pairs = []
        for name, imports in MODULES.items():
            entry_path = os.path.join(entries_dir, f'entry_{name}.scss')
            css_path = os.path.join(build_out_dir, f'{name}.css')
            with open(entry_path, 'w') as f:
                f.write('\n'.join([f"@import '{i}';" for i in imports]) + '\n')
            batch_pairs.append(f'{entry_path}:{css_path}')

        batch_cmd = ['sass', '--no-charset', '--quiet'] + inc_paths + batch_pairs
        batch_res = subprocess.run(batch_cmd, capture_output=True, text=True)

        if batch_res.returncode == 0:
            for name in MODULES.keys():
                css_path = os.path.join(build_out_dir, f'{name}.css')
                success, mod_name, err = write_compiled_module(
                    name, css_path, out_dir, fallback_dir, update_fallback
                )
                if not success:
                    all_success = False
                    print(f"[WARN] Failed to write {mod_name}: {err}", file=sys.stderr)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = [
                    executor.submit(
                        compile_single_module,
                        name, imports, entries_dir, build_out_dir, inc_paths, out_dir, fallback_dir, update_fallback
                    )
                    for name, imports in MODULES.items()
                ]
                for future in concurrent.futures.as_completed(futures):
                    success, name, err = future.result()
                    if not success:
                        all_success = False
                        print(f"[WARN] Failed to compile {name}: {err}", file=sys.stderr)

    # Generar style.css maestro con las directivas @import modulares
    master_lines = [
        '/* ============================================================================== */',
        '/* AGS Master Stylesheet (Modular Architecture)                                  */',
        '/* ============================================================================== */',
    ]
    for name in MODULES.keys():
        master_lines.append(f"@import url('{name}.css');")
    master_css = '\n'.join(master_lines) + '\n'

    try:
        _atomic_write_text(os.path.join(out_dir, 'style.css'), master_css)
    except OSError as e:
        print(f"[WARN] Cannot write style.css to {out_dir}: {e}", file=sys.stderr)
        all_success = False

    # Solo actualizar fallback del repo si se solicitó explícitamente
    if update_fallback:
        try:
            _atomic_write_text(os.path.join(fallback_dir, 'style.css'), master_css)
        except OSError:
            pass

    print(f"[compile_css] Estilos modulares generados exitosamente en: {out_dir}")
    return 0 if all_success else 1

if __name__ == '__main__':
    sys.exit(main())
