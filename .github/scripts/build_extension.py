#!/usr/bin/env python3
"""Configure an extension with AMBuild 2.2 and verify its installable package."""
import argparse
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

# The native-architecture build and package specifics live here, keeping workflow
# wrappers small while letting each project retain its own AMBuild configuration.
PROJECTS = {
    'PoseParameterFix': dict(binary='poseparameter_fix.ext.2.tf2', version='extension/smsdk_config.h', sdk='legacy',
                             files=['gamedata/poseparameter_fix.txt', 'extensions/poseparameter_fix.autoload']),
    'Conplex': dict(directory='Webcon-Conplex', component='conplex', binary='conplex.ext',
                    version='conplex/smsdk_config.h', deps=False, sdk='legacy',
                    files=['gamedata/conplex.games.txt', 'scripting/include/conplex.inc']),
    'Webcon': dict(directory='Webcon-Conplex', component='webcon', binary='webcon.ext',
                   version='webcon/smsdk_config.h', deps=False,
                   files=['scripting/include/webcon.inc']),
    'Accelerator': dict(binary='accelerator.ext', version='product.version', deps=False,
                        files=['gamedata/accelerator.games.txt', 'extensions/accelerator.autoload',
                               'scripting/include/accelerator.inc']),
    'Connect': dict(binary='connect.ext.2.tf2', version='product.version', sdk='legacy', auto_version=True,
                    files=['gamedata/connect.games.txt', 'scripting/include/connect.inc']),
    'ConsoleCleaner': dict(binary='cleaner.ext.2.tf2', version='smsdk_config.h', sdk='manifest',
                           files=['configs/cleaner.cfg', 'extensions/cleaner.autoload']),
    'LoadSoundScript': dict(binary='loadsoundscript.ext.2.tf2', version='sdk/smsdk_config.h', sdk='manifest',
                            package='loadsoundscript', files=['scripting/include/loadsoundscript.inc']),
    'SMJansson': dict(binary='smjansson.ext', version='sdk/smsdk_config.h', deps=False,
                      files=['scripting/include/smjansson.inc']),
    'SourceScramble': dict(binary='sourcescramble.ext', version='smsdk_config.h', plugin=True,
                          files=['scripting/include/sourcescramble.inc', 'plugins/sourcescramble_manager.smx']),
    'TFEconDynamic': dict(binary='tf2econdynamic.ext.2.tf2', version='product.version', sdk='manifest', plugin=True,
                         files=['gamedata/tf2.econ_dynamic.txt', 'scripting/include/tf_econ_dynamic.inc',
                                'plugins/tf_econ_dynamic_compat.smx']),
    'TFMaxSpeedDetour': dict(binary='tf_calcmaxspeed.ext.2.tf2', version='smsdk_config.h', sdk='legacy',
                            files=['gamedata/tf2.calcmaxspeed.txt', 'scripting/include/tf_calcmaxspeed.inc',
                                   'extensions/tf_calcmaxspeed.autoload']),
    'TFMaxVoiceSpeakDelayUnlimiter': dict(binary='TFMaxVoiceSpeakDelayUnlimiter.ext.2.tf2', version='sdk/smsdk_config.h', sdk='legacy'),
    'VScript': dict(binary='vscript.ext.2.tf2', version='product.version', sdk='vscript', auto_version=True,
                    files=['scripting/include/vscript.inc', 'extensions/vscript.autoload']),
}
ROOT = Path(__file__).resolve().parents[2]


def project_path(project):
    return ROOT / PROJECTS[project].get('directory', project)


def default_build_path(project):
    path = project_path(project) / 'build'
    if 'component' in PROJECTS[project]:
        path /= PROJECTS[project]['component']
    return path


def version(project):
    file = project_path(project) / PROJECTS[project]['version']
    content = file.read_text(encoding='utf-8-sig')
    if file.name == 'product.version':
        base = content.strip()
    else:
        match = re.search(r'^#define\s+SMEXT_CONF_VERSION\s+"([^"]+)"', content, re.MULTILINE)
        if not match:
            raise ValueError(f'Cannot locate extension version in {file}')
        base = match.group(1)
    base = base.replace('/', '-')  # SMJansson's native version contains a slash.
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]*', base):
        raise ValueError(f'Invalid release version: {base}')
    count = subprocess.check_output(['git', 'rev-list', '--count', 'HEAD'], cwd=ROOT, text=True).strip()
    return f'{base}.{count}'


def package_path(project, build):
    return build / PROJECTS[project].get('package', 'package')


def extension_binary(project, package, arch, platform):
    extension_dir = package / 'addons/sourcemod/extensions'
    if arch == 'x86_64':
        extension_dir /= 'x64'
    return extension_dir / (PROJECTS[project]['binary'] + ('.dll' if platform == 'windows' else '.so'))


def verify(project, package, arch, platform):
    meta = PROJECTS[project]
    sm = package / 'addons/sourcemod'
    binary = extension_binary(project, package, arch, platform)
    if not binary.is_file() or not binary.stat().st_size:
        raise FileNotFoundError(f'Missing or empty binary: {binary}')
    for file in meta.get('files', []):
        if not (sm / file).is_file():
            raise FileNotFoundError(f'Missing package file: {sm / file}')
    print(f'Verified {binary}')


def exported_symbols(binary):
    output = subprocess.check_output(
        ['nm', '-D', '--defined-only', '--format=posix', str(binary)], text=True)
    # ELF symbol versions are stored separately from names. Match the names that
    # SourceMod's symbols warden sees, including weak exports as a precaution.
    return {line.split()[0].split('@', 1)[0] for line in output.splitlines() if line.strip()}


def verify_linux_symbols(project, package, arch):
    binary = extension_binary(project, package, arch, 'linux')
    cxx = shlex.split(os.environ.get('CXX', 'clang++'))
    runtime = Path(subprocess.check_output(
        cxx + ['-m32' if arch == 'x86' else '-m64', '-print-file-name=libstdc++.so.6'],
        text=True).strip())
    if not runtime.is_file():
        raise FileNotFoundError(f'Cannot locate {arch} libstdc++.so.6: {runtime}')
    exports = exported_symbols(binary)
    if 'GetSMExtAPI' not in exports:
        raise ValueError(f'Missing SourceMod entry point in {binary}')
    collisions = exports & exported_symbols(runtime)
    if collisions:
        raise ValueError(f'{binary} exports libstdc++ symbols: {", ".join(sorted(collisions))}')
    print(f'Verified ELF symbol visibility: {binary}')


def build(project, output, deps, arch):
    meta = PROJECTS[project]
    source = project_path(project)
    sm = deps / 'sourcemod'
    args = [sys.executable, str(source / 'configure.py'), '--sm-path', str(sm),
            '--enable-optimize', '--targets', arch]
    if meta.get('deps', True):
        args += ['--mms-path', str(deps / 'metamod-source')]
    sdk = meta.get('sdk')
    if sdk == 'manifest':
        args += ['--hl2sdk-root', str(deps), '--hl2sdk-manifest-path', str(sm / 'hl2sdk-manifests'), '--sdks=tf2']
    elif sdk == 'legacy':
        args += ['--hl2sdk-root', str(deps)]
        if project == 'Connect':
            args += ['--sdks=tf2']
    elif sdk == 'vscript':
        args += ['--sdk-root', str(deps), '--sdk=tf2']
    if meta.get('plugin'):
        args += ['--no-plugins']  # Same-version plugin is built once in the plugin matrix.
    if meta.get('auto_version'):
        args += ['--enable-auto-versioning']
    if 'component' in meta:
        args += ['--component', meta['component']]
        if project == 'Webcon':
            args += ['--microhttpd-root', str(deps / 'microhttpd')]
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run(args, cwd=output, check=True)
    subprocess.run(['ambuild'], cwd=output, check=True)
    return package_path(project, output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=('version', 'build', 'verify', 'verify-symbols', 'package'))
    parser.add_argument('project', choices=PROJECTS)
    parser.add_argument('--deps', type=Path, default=ROOT / 'deps')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--arch', choices=('x86', 'x86_64'))
    parser.add_argument('--platform', choices=('windows', 'linux'))
    args = parser.parse_args()
    if args.command == 'version':
        print(version(args.project))
        return
    output = (args.output or default_build_path(args.project)).resolve()
    if args.command == 'package':
        print(package_path(args.project, output).relative_to(ROOT).as_posix())
        return
    if not args.arch:
        parser.error('--arch is required for build and verify')
    if args.command == 'build':
        build(args.project, output, args.deps.resolve(), args.arch)
    elif args.command == 'verify-symbols':
        verify_linux_symbols(args.project, package_path(args.project, output), args.arch)
    else:
        if not args.platform:
            parser.error('--platform is required for verify')
        verify(args.project, package_path(args.project, output), args.arch, args.platform)


if __name__ == '__main__':
    main()
