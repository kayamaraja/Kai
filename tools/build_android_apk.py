"""Build the offline Kai Android APK (Chaquopy: Python + Flask inside the APK).

Unlike the earlier WebView shell around https://каи.site, this APK contains the
whole Kai app: Flask/Python (via Chaquopy), the web interface, all bundled HSK
decks, stroke data and every audio recording.  It works without internet.

The build needs Windows, Python 3.12 (the interpreter running this script) and
internet only to download build tools and Python packages.  Everything is kept
under ``data/android`` (JDK 17, Android SDK, Gradle, keystore, caches) and the
result is written to ``dist/Kai-<version>-android.apk``.

Usage:
    .venv\\Scripts\\python.exe -B -X utf8 tools\\build_android_apk.py
    .venv\\Scripts\\python.exe -B -X utf8 tools\\build_android_apk.py --output dist\\Kai.apk
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "mobile" / "android"
TMP_ROOT = ROOT / "data" / "tmp"
DEFAULT_TOOLS_DIR = ROOT / "data" / "android"
VERSION_FILE = ROOT / "tools" / "kai_version_info.txt"
DIST = ROOT / "dist"

JDK_URL = "https://api.adoptium.net/v3/binary/latest/17/ga/windows/x64/jdk/hotspot/normal/eclipse"
CMDLINE_TOOLS_URL = (
    "https://dl.google.com/android/repository/commandlinetools-win-11076708_latest.zip"
)
GRADLE_VERSION = "8.7"
GRADLE_URL = f"https://services.gradle.org/distributions/gradle-{GRADLE_VERSION}-bin.zip"
PLATFORM_PACKAGE = "platforms;android-34"
BUILD_TOOLS_PACKAGE = "build-tools;34.0.0"
ANDROID_PLATFORM = "android-34"
BUILD_TOOLS_VERSION = "34.0.0"

KEYSTORE_NAME = "kai-release.jks"
KEY_ALIAS = "kai"
KEY_PASSWORD = "kaiandroid"
KEY_DNAME = "CN=Kai Android, OU=Kai, O=Kai, C=RU"

# Backend modules copied from the ``kai`` package into the APK (Chaquopy source).
PYTHON_PACKAGE = "kai"
PYTHON_MODULES = (
    "__init__.py",
    "apk_delta.py",
    "app.py",
    "apkg_import.py",
    "backup_service.py",
    "context_words.py",
    "kai_dictionary.py",
    "kai_seed_data.py",
    "pinyin_utils.py",
    "settings_store.py",
    "srs.py",
    "updater.py",
)
STORED_SUFFIXES = {".mp3", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".zip", ".woff", ".woff2"}


def info(message: str) -> None:
    print(message, flush=True)


def app_version() -> str:
    match = re.search(r"StringStruct\('FileVersion',\s*'([^']+)'\)", VERSION_FILE.read_text(encoding="utf-8"))
    if not match:
        raise SystemExit(f"Version not found in {VERSION_FILE}")
    version = match.group(1).strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"Unexpected version format in {VERSION_FILE}: {version!r}")
    return version


def android_version_code(version: str) -> int:
    major, minor, patch = (int(part) for part in version.split("."))
    return major * 10000 + minor * 100 + patch


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(cmd: list[str], env: dict[str, str], *, cwd: Path | None = None,
        stdin_data: bytes | None = None, log_name: str | None = None,
        capture: bool = False) -> subprocess.CompletedProcess:
    """Run a build tool, streaming output to the console or to a log file."""
    printable = " ".join(str(part) for part in cmd)
    info(f"> {printable}")
    if capture:
        return subprocess.run(cmd, cwd=str(cwd or ROOT), env=env, input=stdin_data,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if log_name:
        log_path = TMP_ROOT / "android-build" / log_name
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "wb") as log:
            proc = subprocess.run(cmd, cwd=str(cwd or ROOT), env=env, input=stdin_data,
                                  stdout=log, stderr=subprocess.STDOUT)
        if proc.returncode != 0:
            info(f"--- {log_name} (tail) ---")
            tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
            for line in tail:
                info(line)
        return proc
    return subprocess.run(cmd, cwd=str(cwd or ROOT), env=env, input=stdin_data)


def check(proc: subprocess.CompletedProcess, what: str) -> None:
    if proc.returncode != 0:
        raise SystemExit(f"{what} failed (exit code {proc.returncode})")


def download(url: str, target: Path) -> None:
    """Download with progress through the same proxy env vars as curl."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    opener = urllib.request.build_opener()
    opener.addheaders = [("User-Agent", "Mozilla/5.0 (Kai Android build)")]
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Kai Android build)"})
    info(f"Downloading {url}")
    with opener.open(request, timeout=120) as response, open(partial, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        downloaded = 0
        next_report = 25 * 1024 * 1024
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            downloaded += len(chunk)
            if downloaded >= next_report:
                if total:
                    info(f"  {downloaded // (1024 * 1024)} / {total // (1024 * 1024)} MB")
                else:
                    info(f"  {downloaded // (1024 * 1024)} MB")
                next_report += 25 * 1024 * 1024
    if total and downloaded != total:
        partial.unlink(missing_ok=True)
        raise SystemExit(f"Download incomplete: {downloaded} of {total} bytes ({url})")
    partial.replace(target)
    info(f"  saved {target.name} ({downloaded:,} bytes)")


def extract_zip(archive: Path, destination: Path) -> None:
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(destination)


def move_tree(source: Path, destination: Path) -> None:
    """Replace destination with source (handles existing partial trees)."""
    if destination.exists():
        shutil.rmtree(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(destination))


def ensure_jdk(tools_dir: Path) -> Path:
    jdk_home = tools_dir / "jdk17"
    if (jdk_home / "bin" / "javac.exe").is_file() and (jdk_home / "bin" / "java.exe").is_file():
        return jdk_home
    archive = TMP_ROOT / "android-downloads" / "jdk17.zip"
    info("JDK 17 not found, fetching Temurin JDK 17 (~190 MB)...")
    download(JDK_URL, archive)
    extract_dir = TMP_ROOT / "android-downloads" / "jdk17-extract"
    extract_zip(archive, extract_dir)
    top = [p for p in extract_dir.iterdir() if p.is_dir()]
    if len(top) != 1:
        raise SystemExit("Unexpected JDK archive layout")
    move_tree(top[0], jdk_home)
    shutil.rmtree(extract_dir, ignore_errors=True)
    archive.unlink(missing_ok=True)
    if not (jdk_home / "bin" / "javac.exe").is_file():
        raise SystemExit("JDK extraction failed: javac.exe not found")
    return jdk_home


def ensure_cmdline_tools(tools_dir: Path, sdk_root: Path) -> Path:
    sdkmanager = sdk_root / "cmdline-tools" / "latest" / "bin" / "sdkmanager.bat"
    if sdkmanager.is_file():
        return sdkmanager
    archive = TMP_ROOT / "android-downloads" / "cmdline-tools.zip"
    info("Android command-line tools not found, fetching (~150 MB)...")
    download(CMDLINE_TOOLS_URL, archive)
    extract_dir = TMP_ROOT / "android-downloads" / "cmdline-tools-extract"
    extract_zip(archive, extract_dir)
    top = extract_dir / "cmdline-tools"
    if not (top / "bin" / "sdkmanager.bat").is_file():
        raise SystemExit("Unexpected Android cmdline-tools archive layout")
    move_tree(top, sdk_root / "cmdline-tools" / "latest")
    shutil.rmtree(extract_dir, ignore_errors=True)
    archive.unlink(missing_ok=True)
    if not sdkmanager.is_file():
        raise SystemExit("sdkmanager.bat not found after extraction")
    return sdkmanager


def ensure_gradle(tools_dir: Path) -> Path:
    gradle_home = tools_dir / f"gradle-{GRADLE_VERSION}"
    gradle_bat = gradle_home / "bin" / "gradle.bat"
    if gradle_bat.is_file():
        return gradle_bat
    archive = TMP_ROOT / "android-downloads" / f"gradle-{GRADLE_VERSION}-bin.zip"
    info(f"Gradle {GRADLE_VERSION} not found, fetching (~130 MB)...")
    download(GRADLE_URL, archive)
    extract_dir = TMP_ROOT / "android-downloads" / "gradle-extract"
    extract_zip(archive, extract_dir)
    top = [p for p in extract_dir.iterdir() if p.is_dir()]
    if len(top) != 1:
        raise SystemExit("Unexpected Gradle archive layout")
    move_tree(top[0], gradle_home)
    shutil.rmtree(extract_dir, ignore_errors=True)
    archive.unlink(missing_ok=True)
    if not gradle_bat.is_file():
        raise SystemExit("gradle.bat not found after extraction")
    return gradle_bat


def proxy_url() -> str:
    return (os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
            or os.environ.get("https_proxy") or os.environ.get("http_proxy") or "").strip()


def proxy_args_for_sdkmanager() -> list[str]:
    proxy = proxy_url()
    if not proxy:
        return []
    parsed = urllib.parse.urlsplit(proxy if "://" in proxy else "http://" + proxy)
    if not parsed.hostname:
        return []
    kind = "socks" if parsed.scheme.lower().startswith("socks") else "http"
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    return ["--proxy=" + kind, "--proxy_host=" + parsed.hostname, "--proxy_port=" + str(port)]


def proxy_jvm_args() -> list[str]:
    proxy = proxy_url()
    if not proxy:
        return []
    parsed = urllib.parse.urlsplit(proxy if "://" in proxy else "http://" + proxy)
    if not parsed.hostname:
        return []
    host = parsed.hostname
    port = str(parsed.port or (443 if parsed.scheme.lower() == "https" else 80))
    return [
        f"-Dhttp.proxyHost={host}", f"-Dhttp.proxyPort={port}",
        f"-Dhttps.proxyHost={host}", f"-Dhttps.proxyPort={port}",
        "-Dhttp.nonProxyHosts=localhost",
        "-Dhttps.nonProxyHosts=localhost",
    ]


def ensure_sdk_packages(sdk_root: Path, sdkmanager: Path, env: dict[str, str]) -> None:
    android_jar = sdk_root / "platforms" / ANDROID_PLATFORM / "android.jar"
    build_tools = sdk_root / "build-tools" / BUILD_TOOLS_VERSION
    needed = ["aapt2.exe", "d8.bat", "zipalign.exe", "apksigner.bat"]
    if android_jar.is_file() and all((build_tools / name).is_file() for name in needed):
        return
    info("Installing Android SDK packages (platform 34 + build-tools 34.0.0)...")
    proxy = proxy_args_for_sdkmanager()
    base = [str(sdkmanager), "--sdk_root=" + str(sdk_root)]
    if proxy:
        info("sdkmanager proxy: " + " ".join(proxy))
    yes = b"y\n" * 60
    run(base + ["--licenses"], env, stdin_data=yes, log_name="sdk-licenses.log")
    proc = run(base + proxy + ["--verbose", PLATFORM_PACKAGE, BUILD_TOOLS_PACKAGE], env,
               stdin_data=yes, log_name="sdk-packages.log")
    if proc.returncode != 0 or not android_jar.is_file() or not all(
            (build_tools / name).is_file() for name in needed):
        raise SystemExit("Android SDK package installation failed; see above")


def build_env(jdk_home: Path, sdk_root: Path, build_tools: Path, tools_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["JAVA_HOME"] = str(jdk_home)
    env["ANDROID_HOME"] = str(sdk_root)
    env["ANDROID_SDK_ROOT"] = str(sdk_root)
    env["TEMP"] = str(TMP_ROOT)
    env["TMP"] = str(TMP_ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["GRADLE_USER_HOME"] = str(tools_dir / "gradle-home")
    path_parts = [
        str(jdk_home / "bin"),
        str(build_tools),
        str(sdk_root / "platform-tools"),
        str(sdk_root / "cmdline-tools" / "latest" / "bin"),
    ]
    env["PATH"] = os.pathsep.join(path_parts + [env.get("PATH", "")])
    return env


def ensure_keystore(jdk_home: Path, tools_dir: Path, env: dict[str, str]) -> Path:
    keystore = tools_dir / KEYSTORE_NAME
    if keystore.is_file():
        return keystore
    info("Creating local Android signing key (keep data/android/kai-release.jks for updates)...")
    proc = run([
        str(jdk_home / "bin" / "keytool.exe"),
        "-genkeypair", "-v",
        "-keystore", str(keystore),
        "-storepass", KEY_PASSWORD,
        "-keypass", KEY_PASSWORD,
        "-alias", KEY_ALIAS,
        "-keyalg", "RSA",
        "-keysize", "2048",
        "-validity", "10000",
        "-dname", KEY_DNAME,
    ], env, capture=True)
    if proc.returncode != 0:
        info(proc.stdout.decode("utf-8", errors="replace"))
        raise SystemExit("keytool failed to create the signing key")
    return keystore


def stage_python_sources(tools_dir: Path) -> Path:
    """Copy the ``kai`` package into a clean Chaquopy source directory."""
    dest = tools_dir / "python-src"
    if dest.exists():
        shutil.rmtree(dest)
    package_dir = dest / PYTHON_PACKAGE
    package_dir.mkdir(parents=True)
    for name in PYTHON_MODULES:
        src = ROOT / PYTHON_PACKAGE / name
        if not src.is_file():
            raise SystemExit(f"Python module not found: {src}")
        shutil.copy2(src, package_dir / name)
    info(f"Staged Python package {PYTHON_PACKAGE}/: {', '.join(PYTHON_MODULES)}")
    return dest


def build_webroot_zip(output: Path) -> tuple[str, int, int]:
    """Pack templates/ and static/ (without user deck media) into webroot.zip."""
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(output.name + ".part")
    entries: list[tuple[str, Path]] = []
    for top in ("templates", "static"):
        base = ROOT / top
        if not base.is_dir():
            raise SystemExit(f"Directory not found: {base}")
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith(("static/audio/decks/", "static/audio/tmp/")):
                continue
            if path.suffix.lower() in {".lnk", ".pyc"} or "__pycache__" in path.parts:
                continue
            entries.append((rel, path))
    entries.sort(key=lambda item: item[0])
    total_bytes = 0
    with zipfile.ZipFile(partial, "w", allowZip64=True) as archive:
        for arcname, path in entries:
            stat = path.stat()
            total_bytes += stat.st_size
            compress = zipfile.ZIP_STORED if path.suffix.lower() in STORED_SUFFIXES else zipfile.ZIP_DEFLATED
            info_entry = zipfile.ZipInfo.from_file(path, arcname)
            info_entry.compress_type = compress
            with path.open("rb") as src, archive.open(info_entry, "w", force_zip64=stat.st_size >= 2**31) as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
    os.replace(partial, output)
    digest = sha256_file(output).upper()
    info(f"Packed webroot.zip: {len(entries)} files, {total_bytes:,} bytes raw, "
         f"{output.stat().st_size:,} bytes zip")
    return digest, len(entries), total_bytes


def verify_apk(apk: Path, build_tools: Path, env: dict[str, str]) -> None:
    apksigner = str(build_tools / "apksigner.bat")
    verify = run([apksigner, "verify", "--verbose", "--print-certs", str(apk)], env, capture=True)
    if verify.returncode != 0:
        info(verify.stdout.decode("utf-8", errors="replace"))
        raise SystemExit("apksigner verify failed")
    for line in verify.stdout.decode("utf-8", errors="replace").splitlines():
        if line.startswith("Verified using") or line.startswith("Signer #1 certificate SHA-256"):
            info("  " + line)
    aapt2 = str(build_tools / "aapt2.exe")
    badging = run([aapt2, "dump", "badging", str(apk)], env, capture=True)
    if badging.returncode != 0:
        info(badging.stdout.decode("utf-8", errors="replace"))
        raise SystemExit("aapt2 dump badging failed")
    for line in badging.stdout.decode("utf-8", errors="replace").splitlines():
        if (line.startswith("package:") or line.startswith("sdkVersion:")
                or line.startswith("targetSdkVersion:") or line.startswith("application-label:")
                or line.startswith("launchable-activity:")):
            info("  " + line)
    with zipfile.ZipFile(apk) as zf:
        names = set(zf.namelist())
        required = {"assets/webroot.zip", "classes.dex", "AndroidManifest.xml"}
        missing = sorted(required - names)
        if missing:
            raise SystemExit("APK is missing: " + ", ".join(missing))
        abis = sorted({name.split("/")[1] for name in names if name.startswith("lib/") and name.endswith(".so")})
        info("  native ABIs: " + ", ".join(abis) if abis else "  WARNING: no native ABIs found in APK")
        if not any(name.startswith("assets/chaquopy/") for name in names):
            raise SystemExit("APK has no Chaquopy assets")


def gradle_build(gradle_bat: Path, env: dict[str, str], props: dict[str, str],
                 log_name: str = "gradle-build.log") -> None:
    log_path = TMP_ROOT / "android-build" / log_name
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(gradle_bat), "--no-daemon", "--console=plain", *proxy_jvm_args()]
    for key, value in props.items():
        cmd.append(f"-P{key}={value}")
    cmd.extend([":app:assembleRelease"])
    info("> gradle :app:assembleRelease")
    env = env.copy()
    env["PYTHONUTF8"] = "1"
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(cmd, cwd=str(PROJECT), env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
        assert proc.stdout is not None
        tail: list[str] = []
        for raw_line in proc.stdout:
            log.write(raw_line)
            line = raw_line.decode("utf-8", errors="replace").rstrip()
            tail.append(line)
            if len(tail) > 120:
                tail.pop(0)
        code = proc.wait()
    if code != 0:
        info(f"--- {log_name} (tail) ---")
        for line in tail[-70:]:
            info(line)
        raise SystemExit(f"Gradle build failed (exit code {code}); full log: {log_path}")
    for line in tail[-6:]:
        info("  " + line)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the offline Kai Android APK")
    parser.add_argument("--tools-dir", default=str(DEFAULT_TOOLS_DIR),
                        help="directory for the portable JDK/SDK/Gradle/keystore (default: data/android)")
    parser.add_argument("--output", default=None,
                        help="output APK path (default: dist/Kai-<version>-android.apk)")
    args = parser.parse_args(argv)

    if os.name != "nt":
        info("This script targets Windows (portable JDK and .bat build tools).")
        return 1

    version = app_version()
    version_code = android_version_code(version)
    tools_dir = Path(args.tools_dir).expanduser().resolve()
    default_name = f"Kai-{version}-android.apk"
    output = Path(args.output).expanduser() if args.output else DIST / default_name
    if not output.is_absolute():
        output = ROOT / output
    tools_dir.mkdir(parents=True, exist_ok=True)
    TMP_ROOT.mkdir(parents=True, exist_ok=True)

    for required in (PROJECT / "settings.gradle", PROJECT / "app" / "build.gradle",
                     PROJECT / "app" / "src" / "main" / "python" / "android_entry.py"):
        if not required.exists():
            raise SystemExit(f"Android project file not found: {required}")

    info(f"Kai Android {version} (versionCode {version_code})")
    jdk_home = ensure_jdk(tools_dir)
    sdk_root = tools_dir / "sdk"
    sdkmanager = ensure_cmdline_tools(tools_dir, sdk_root)
    env = build_env(jdk_home, sdk_root, sdk_root / "build-tools" / BUILD_TOOLS_VERSION, tools_dir)
    ensure_sdk_packages(sdk_root, sdkmanager, env)
    build_tools = sdk_root / "build-tools" / BUILD_TOOLS_VERSION
    env = build_env(jdk_home, sdk_root, build_tools, tools_dir)
    gradle_bat = ensure_gradle(tools_dir)
    keystore = ensure_keystore(jdk_home, tools_dir, env)

    python_src = stage_python_sources(tools_dir)
    webroot_zip = tools_dir / "webroot" / "webroot.zip"
    webroot_digest, webroot_files, webroot_bytes = build_webroot_zip(webroot_zip)
    webroot_id = f"{version}-{webroot_digest[:12].lower()}"
    info(f"Webroot id: {webroot_id}")

    props = {
        "kaiVersionName": version,
        "kaiVersionCode": str(version_code),
        "kaiWebrootId": webroot_id,
        "kaiBuildPython": sys.executable,
        "kaiPythonSrc": str(python_src),
        "kaiWebrootAssets": str(webroot_zip.parent),
        "kaiKeystore": str(keystore),
        "kaiKeystorePassword": KEY_PASSWORD,
        "kaiKeyAlias": KEY_ALIAS,
        "kaiKeyPassword": KEY_PASSWORD,
    }
    gradle_build(gradle_bat, env, props)

    built = PROJECT / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"
    if not built.is_file():
        raise SystemExit(f"Gradle finished but APK not found: {built}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.unlink(missing_ok=True)
    shutil.copy2(built, output)
    for suffix in (".idsig", ".idsig.part"):
        Path(str(output) + suffix).unlink(missing_ok=True)

    verify_apk(output, build_tools, env)
    size = output.stat().st_size
    digest = sha256_file(output).upper()
    info(f"Built {output} ({size:,} bytes)")
    info(f"  inside: webroot.zip {webroot_files} files / {webroot_bytes:,} bytes raw")
    info("SHA256 " + digest)

    legacy = DIST / "Kai-android.apk"
    if legacy.exists() and legacy.resolve() != output.resolve():
        legacy.unlink(missing_ok=True)
        info(f"Removed obsolete {legacy.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
