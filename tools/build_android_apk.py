"""Build the Kai Android WebView wrapper APK without Gradle.

The APK is a thin shell around the public web app (https://каи.site /
https://xn--80aqe.site): it needs internet on the phone and the demo server
(start_demo.cmd) running on the PC.

On the first run the script downloads a portable JDK 17 and the Android
command-line tools, then installs platform 34 and build-tools 34.0.0 into
``data/android`` (all ignored by git, kept on E:).  Later runs reuse them.
The APK is signed with a local self-signed key ``data/android/kai-release.jks``
(created on first run; keep it to install updates over the existing app) and
written to ``dist/Kai-android.apk``.

Usage:
    .venv\\Scripts\\python.exe -B -X utf8 tools\\build_android_apk.py
    .venv\\Scripts\\python.exe -B -X utf8 tools\\build_android_apk.py --output dist\\Kai.apk
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "mobile" / "android"
TMP_ROOT = ROOT / "data" / "tmp"
DEFAULT_TOOLS_DIR = ROOT / "data" / "android"
DEFAULT_OUTPUT = ROOT / "dist" / "Kai-android.apk"

JDK_URL = "https://api.adoptium.net/v3/binary/latest/17/ga/windows/x64/jdk/hotspot/normal/eclipse"
CMDLINE_TOOLS_URL = (
    "https://dl.google.com/android/repository/commandlinetools-win-11076708_latest.zip"
)
PLATFORM_PACKAGE = "platforms;android-34"
BUILD_TOOLS_PACKAGE = "build-tools;34.0.0"
ANDROID_PLATFORM = "android-34"
BUILD_TOOLS_VERSION = "34.0.0"
BUILD_TOOLS_VERSION_NAME = "34.0.0"

MIN_SDK = 24
TARGET_SDK = 34
VERSION_CODE = 1
VERSION_NAME = "1.0.0"

KEYSTORE_NAME = "kai-release.jks"
KEY_ALIAS = "kai"
KEY_PASSWORD = "kaiandroid"
KEY_DNAME = "CN=Kai Android, OU=Kai, O=Kai, C=RU"


def info(message: str) -> None:
    print(message, flush=True)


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
            tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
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
    # Some mirrors (GitHub release assets) reject the default Python-urllib UA.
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


def proxy_args_for_sdkmanager() -> list[str]:
    proxy = (os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
             or os.environ.get("https_proxy") or os.environ.get("http_proxy") or "").strip()
    if not proxy:
        return []
    parsed = urllib.parse.urlsplit(proxy if "://" in proxy else "http://" + proxy)
    if not parsed.hostname:
        return []
    kind = "socks" if parsed.scheme.lower().startswith("socks") else "http"
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    return ["--proxy=" + kind, "--proxy_host=" + parsed.hostname, "--proxy_port=" + str(port)]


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
    # Accept licenses first (prints a lot on first run; failures are harmless
    # when everything is already accepted).
    run(base + ["--licenses"], env, stdin_data=yes, log_name="sdk-licenses.log")
    proc = run(base + proxy + ["--verbose", PLATFORM_PACKAGE, BUILD_TOOLS_PACKAGE], env,
               stdin_data=yes, log_name="sdk-packages.log")
    if proc.returncode != 0 or not android_jar.is_file() or not all(
            (build_tools / name).is_file() for name in needed):
        raise SystemExit("Android SDK package installation failed; see above")


def build_env(jdk_home: Path, sdk_root: Path, build_tools: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["JAVA_HOME"] = str(jdk_home)
    env["ANDROID_HOME"] = str(sdk_root)
    env["ANDROID_SDK_ROOT"] = str(sdk_root)
    env["TEMP"] = str(TMP_ROOT)
    env["TMP"] = str(TMP_ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    path_parts = [
        str(jdk_home / "bin"),
        str(build_tools),
        str(sdk_root / "platform-tools"),
        str(sdk_root / "cmdline-tools" / "latest" / "bin"),
    ]
    env["PATH"] = os.pathsep.join(path_parts + [env.get("PATH", "")])
    return env


def zip_apk_with_dex(base_apk: Path, classes_dex: Path, output: Path) -> None:
    """Copy the resource APK and add classes.dex, keeping entry compression."""
    with zipfile.ZipFile(base_apk, "r") as src, zipfile.ZipFile(output, "w") as dst:
        for item in src.infolist():
            new_info = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            new_info.compress_type = item.compress_type
            new_info.external_attr = item.external_attr
            new_info.internal_attr = item.internal_attr
            new_info.create_system = item.create_system
            dst.writestr(new_info, src.read(item.filename))
        dst.write(classes_dex, "classes.dex", compress_type=zipfile.ZIP_DEFLATED)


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build dist/Kai-android.apk without Gradle")
    parser.add_argument("--tools-dir", default=str(DEFAULT_TOOLS_DIR),
                        help="directory for the portable JDK/SDK/keystore (default: data/android)")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT),
                        help="output APK path (default: dist/Kai-android.apk)")
    args = parser.parse_args(argv)

    if os.name != "nt":
        info("This script targets Windows (portable JDK and .bat build tools).")
        return 1

    tools_dir = Path(args.tools_dir).expanduser().resolve()
    output = Path(args.output).expanduser()
    if not output.is_absolute():
        output = ROOT / output
    tools_dir.mkdir(parents=True, exist_ok=True)
    TMP_ROOT.mkdir(parents=True, exist_ok=True)

    manifest = SRC / "AndroidManifest.xml"
    res_dir = SRC / "res"
    java_dir = SRC / "java"
    for required in (manifest, res_dir, java_dir):
        if not required.exists():
            raise SystemExit(f"Android source not found: {required}")

    jdk_home = ensure_jdk(tools_dir)
    sdk_root = tools_dir / "sdk"
    sdkmanager = ensure_cmdline_tools(tools_dir, sdk_root)
    env = build_env(jdk_home, sdk_root, sdk_root / "build-tools" / BUILD_TOOLS_VERSION)
    ensure_sdk_packages(sdk_root, sdkmanager, env)

    android_jar = sdk_root / "platforms" / ANDROID_PLATFORM / "android.jar"
    build_tools = sdk_root / "build-tools" / BUILD_TOOLS_VERSION
    env = build_env(jdk_home, sdk_root, build_tools)
    aapt2 = str(build_tools / "aapt2.exe")
    zipalign = str(build_tools / "zipalign.exe")
    d8 = str(build_tools / "d8.bat")
    apksigner = str(build_tools / "apksigner.bat")
    javac = str(jdk_home / "bin" / "javac.exe")
    jar = str(jdk_home / "bin" / "jar.exe")

    work = TMP_ROOT / "android-build"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    gen_dir = work / "gen"
    classes_dir = work / "classes"
    dex_dir = work / "dex"
    gen_dir.mkdir()
    classes_dir.mkdir()
    dex_dir.mkdir()

    # 1. Compile resources and link the resource-only APK.
    compiled_res = work / "compiled-res.zip"
    check(run([aapt2, "compile", "--dir", str(res_dir), "-o", str(compiled_res)], env), "aapt2 compile")
    base_apk = work / "base-unsigned.apk"
    check(run([
        aapt2, "link",
        "-o", str(base_apk),
        "-I", str(android_jar),
        "--manifest", str(manifest),
        "--java", str(gen_dir),
        "--min-sdk-version", str(MIN_SDK),
        "--target-sdk-version", str(TARGET_SDK),
        "--version-code", str(VERSION_CODE),
        "--version-name", VERSION_NAME,
        # Compiled resources are positional inputs (base resources); -R is overlays.
        str(compiled_res),
    ], env), "aapt2 link")

    # 2. Compile Java sources (R.java from aapt2 + MainActivity and friends).
    sources = sorted(str(p) for p in java_dir.rglob("*.java"))
    sources += sorted(str(p) for p in gen_dir.rglob("*.java"))
    if not any(p.endswith("MainActivity.java") for p in sources):
        raise SystemExit("MainActivity.java not found")
    check(run([
        javac,
        "-encoding", "UTF-8",
        "-source", "11", "-target", "11",
        "-Xlint:-options",
        "-classpath", str(android_jar),
        "-d", str(classes_dir),
        *sources,
    ], env), "javac")

    # 3. Dex the classes.
    classes_jar = work / "classes.jar"
    check(run([jar, "cf", str(classes_jar), "-C", str(classes_dir), "."], env), "jar")
    check(run([
        d8,
        "--release",
        "--lib", str(android_jar),
        "--min-api", str(MIN_SDK),
        "--output", str(dex_dir),
        str(classes_jar),
    ], env), "d8")
    classes_dex = dex_dir / "classes.dex"
    if not classes_dex.is_file():
        raise SystemExit("d8 did not produce classes.dex")

    # 4. Put classes.dex into the APK, align and sign.
    unaligned = work / "unaligned.apk"
    zip_apk_with_dex(base_apk, classes_dex, unaligned)
    aligned = work / "aligned.apk"
    check(run([zipalign, "-p", "-f", "4", str(unaligned), str(aligned)], env), "zipalign")
    check(run([zipalign, "-c", "-p", "4", str(aligned)], env), "zipalign check")

    keystore = ensure_keystore(jdk_home, tools_dir, env)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.unlink(missing_ok=True)
    check(run([
        apksigner, "sign",
        "--ks", str(keystore),
        "--ks-key-alias", KEY_ALIAS,
        "--ks-pass", "pass:" + KEY_PASSWORD,
        "--key-pass", "pass:" + KEY_PASSWORD,
        "--v4-signing-enabled", "false",
        "--out", str(output),
        str(aligned),
    ], env), "apksigner sign")
    for suffix in (".idsig", ".idsig.part"):
        sidecar = Path(str(output) + suffix)
        if sidecar.exists():
            sidecar.unlink()

    verify = run([apksigner, "verify", "--verbose", "--print-certs", str(output)], env, capture=True)
    if verify.returncode != 0:
        info(verify.stdout.decode("utf-8", errors="replace"))
        raise SystemExit("apksigner verify failed")
    verify_text = verify.stdout.decode("utf-8", errors="replace")
    for line in verify_text.splitlines():
        if line.startswith("Verified using") or line.startswith("Signer #1 certificate SHA-256"):
            info("  " + line)

    badging = run([aapt2, "dump", "badging", str(output)], env, capture=True)
    if badging.returncode != 0:
        info(badging.stdout.decode("utf-8", errors="replace"))
        raise SystemExit("aapt2 dump badging failed")
    for line in badging.stdout.decode("utf-8", errors="replace").splitlines():
        if (line.startswith("package:") or line.startswith("sdkVersion:")
                or line.startswith("targetSdkVersion:") or line.startswith("application-label:")
                or line.startswith("launchable-activity:")):
            info("  " + line)

    size = output.stat().st_size
    digest = hashlib.sha256(output.read_bytes()).hexdigest().upper()
    info(f"Built {output} ({size:,} bytes)")
    info("SHA256 " + digest)
    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
