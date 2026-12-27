package site.kai.app;

import android.content.Context;
import android.util.Log;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * Extracts the bundled offline web root (templates + static + audio) from the
 * APK asset {@code webroot.zip} into private app storage on first launch.
 *
 * The archive is extracted once per version; on app updates user-imported deck
 * audio ({@code static/audio/decks}) and any extra stroke cache files are
 * carried over into the new web root.
 */
final class WebRootInstaller {
    private static final String TAG = "KaiWebRoot";
    private static final String ASSET_ZIP = "webroot.zip";
    private static final String MARKER = ".webroot-id";
    private static final String CURRENT = "current.txt";

    interface Listener {
        void onProgress(int percent, String detail);
    }

    private WebRootInstaller() {
    }

    static File ensure(Context context, String webrootId, Listener listener) throws IOException {
        File base = new File(context.getFilesDir(), "kai-webroot");
        String safeId = webrootId.replaceAll("[^A-Za-z0-9._-]", "_");
        if (safeId.isEmpty()) {
            safeId = "webroot";
        }
        File target = new File(base, safeId);
        if (isValid(target, webrootId)) {
            if (listener != null) {
                listener.onProgress(100, "Файлы уже подготовлены");
            }
            return target;
        }

        File currentFile = new File(base, CURRENT);
        File oldDir = null;
        String oldName = currentFile.isFile() ? readText(currentFile).trim() : "";
        if (!oldName.isEmpty()) {
            File candidate = new File(base, oldName);
            if (candidate.isDirectory() && !candidate.equals(target)) {
                oldDir = candidate;
            }
        }
        if (oldDir == null && base.isDirectory()) {
            File[] children = base.listFiles();
            if (children != null) {
                for (File child : children) {
                    if (child.isDirectory() && !child.getName().endsWith(".tmp") && !child.equals(target)) {
                        oldDir = child;
                        break;
                    }
                }
            }
        }

        if (!base.isDirectory() && !base.mkdirs()) {
            throw new IOException("Не удалось создать папку данных: " + base);
        }
        File tmp = new File(base, safeId + ".tmp");
        deleteRecursive(tmp);
        if (!tmp.mkdirs()) {
            throw new IOException("Не удалось создать папку: " + tmp);
        }

        if (listener != null) {
            listener.onProgress(0, "Распаковка файлов…");
        }
        try {
            extractZip(context, tmp, listener);
            if (!new File(tmp, "templates/index.html").isFile()
                    || !new File(tmp, "static/js/main.js").isFile()) {
                throw new IOException("В установочных файлах нет webroot.zip");
            }
            if (oldDir != null && oldDir.isDirectory()) {
                copyMissing(new File(oldDir, "static/audio/decks"),
                        new File(tmp, "static/audio/decks"), true);
                copyMissing(new File(oldDir, "static/vendor/hanzi-writer-data"),
                        new File(tmp, "static/vendor/hanzi-writer-data"), false);
            }
            writeText(new File(tmp, MARKER), webrootId);
            if (target.exists()) {
                deleteRecursive(target);
            }
            if (!tmp.renameTo(target)) {
                copyMissing(tmp, target, true);
                deleteRecursive(tmp);
            }
            if (!isValid(target, webrootId)) {
                deleteRecursive(target);
                throw new IOException("Не удалось подготовить файлы приложения");
            }
            writeText(currentFile, safeId);
            if (oldDir != null && oldDir.isDirectory() && !oldDir.equals(target)) {
                deleteRecursive(oldDir);
            }
            File[] children = base.listFiles();
            if (children != null) {
                for (File child : children) {
                    if (child.isDirectory() && child.getName().endsWith(".tmp") && !child.equals(tmp)) {
                        deleteRecursive(child);
                    }
                }
            }
            if (listener != null) {
                listener.onProgress(100, "Файлы готовы");
            }
            return target;
        } catch (IOException | RuntimeException e) {
            deleteRecursive(tmp);
            throw e;
        }
    }

    private static void extractZip(Context context, File tmp, Listener listener) throws IOException {
        long total = zipUncompressedSize(context);
        long done = 0;
        int lastPercent = -1;
        String tmpPath = tmp.getCanonicalPath() + File.separator;
        byte[] buffer = new byte[1 << 16];
        try (InputStream raw = context.getAssets().open(ASSET_ZIP);
             ZipInputStream zip = new ZipInputStream(new BufferedInputStream(raw, 1 << 16))) {
            ZipEntry entry;
            while ((entry = zip.getNextEntry()) != null) {
                try {
                    String name = entry.getName().replace('\\', '/');
                    if (name.isEmpty() || name.startsWith("/") || name.equals("..")
                            || name.contains("../")) {
                        continue;
                    }
                    File out = new File(tmp, name);
                    if (!out.getCanonicalPath().startsWith(tmpPath)) {
                        continue;
                    }
                    if (entry.isDirectory()) {
                        if (!out.isDirectory() && !out.mkdirs()) {
                            throw new IOException("Не удалось создать папку: " + out);
                        }
                        continue;
                    }
                    File parent = out.getParentFile();
                    if (parent != null && !parent.isDirectory() && !parent.mkdirs()) {
                        throw new IOException("Не удалось создать папку: " + parent);
                    }
                    try (OutputStream os = new BufferedOutputStream(new FileOutputStream(out), 1 << 16)) {
                        int n;
                        while ((n = zip.read(buffer)) > 0) {
                            os.write(buffer, 0, n);
                            done += n;
                            if (total > 0 && listener != null) {
                                int pct = (int) Math.min(99L, done * 100L / total);
                                if (pct != lastPercent) {
                                    lastPercent = pct;
                                    listener.onProgress(pct, "Распаковка файлов…");
                                }
                            }
                        }
                    }
                } finally {
                    zip.closeEntry();
                }
            }
        }
    }

    private static boolean isValid(File dir, String webrootId) {
        File marker = new File(dir, MARKER);
        return dir.isDirectory()
                && new File(dir, "templates/index.html").isFile()
                && new File(dir, "static/js/main.js").isFile()
                && marker.isFile()
                && readText(marker).equals(webrootId);
    }

    private static long zipUncompressedSize(Context context) {
        long total = 0;
        try (InputStream raw = context.getAssets().open(ASSET_ZIP);
             ZipInputStream zip = new ZipInputStream(new BufferedInputStream(raw, 1 << 16))) {
            ZipEntry entry;
            while ((entry = zip.getNextEntry()) != null) {
                if (entry.getSize() > 0) {
                    total += entry.getSize();
                }
                zip.closeEntry();
            }
        } catch (IOException e) {
            Log.w(TAG, "Cannot measure webroot.zip", e);
            return 0;
        }
        return total;
    }

    private static void copyMissing(File src, File dst, boolean overwrite) throws IOException {
        if (!src.exists()) {
            return;
        }
        if (src.isDirectory()) {
            if (!dst.isDirectory() && !dst.mkdirs()) {
                throw new IOException("Не удалось создать папку: " + dst);
            }
            File[] children = src.listFiles();
            if (children != null) {
                for (File child : children) {
                    copyMissing(child, new File(dst, child.getName()), overwrite);
                }
            }
            return;
        }
        if (dst.exists() && !overwrite) {
            return;
        }
        File parent = dst.getParentFile();
        if (parent != null && !parent.isDirectory() && !parent.mkdirs()) {
            throw new IOException("Не удалось создать папку: " + parent);
        }
        byte[] buffer = new byte[1 << 16];
        try (InputStream in = new FileInputStream(src);
             OutputStream out = new BufferedOutputStream(new FileOutputStream(dst), 1 << 16)) {
            int n;
            while ((n = in.read(buffer)) > 0) {
                out.write(buffer, 0, n);
            }
        }
    }

    private static void deleteRecursive(File file) {
        if (file == null || !file.exists()) {
            return;
        }
        if (file.isDirectory()) {
            File[] children = file.listFiles();
            if (children != null) {
                for (File child : children) {
                    deleteRecursive(child);
                }
            }
        }
        //noinspection ResultOfMethodCallIgnored
        file.delete();
    }

    private static String readText(File file) {
        try (InputStream in = new FileInputStream(file)) {
            byte[] data = new byte[(int) Math.min(file.length(), 65536)];
            int read = 0;
            while (read < data.length) {
                int n = in.read(data, read, data.length - read);
                if (n < 0) {
                    break;
                }
                read += n;
            }
            return new String(data, 0, read, StandardCharsets.UTF_8);
        } catch (IOException e) {
            return "";
        }
    }

    private static void writeText(File file, String text) throws IOException {
        File parent = file.getParentFile();
        if (parent != null && !parent.isDirectory() && !parent.mkdirs()) {
            throw new IOException("Не удалось создать папку: " + parent);
        }
        try (OutputStream out = new FileOutputStream(file)) {
            out.write(text.getBytes(StandardCharsets.UTF_8));
        }
    }
}
