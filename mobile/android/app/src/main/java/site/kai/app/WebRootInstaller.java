package site.kai.app;

import android.content.Context;
import android.util.Log;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.zip.CRC32;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * Maintains the offline web root (templates + static + audio) extracted from
 * the APK asset {@code webroot.zip} in one permanent directory
 * ({@code files/kai-webroot/current}).
 *
 * On the first launch of a new version the directory is updated in place:
 * unchanged files (matching size and CRC-32 from the previous manifest or the
 * file itself) are left untouched, changed files are replaced one by one and
 * files that no longer ship are removed.  User-imported deck audio
 * ({@code static/audio/decks}) and extra stroke data
 * ({@code static/vendor/hanzi-writer-data}) are never deleted.  Directories of
 * the old per-version layout ({@code files/kai-webroot/<version>-<hash>}) are
 * migrated once and then removed, so the app never keeps two copies of its
 * web root.
 */
final class WebRootInstaller {
    private static final String TAG = "KaiWebRoot";
    private static final String ASSET_ZIP = "webroot.zip";
    private static final String CURRENT_DIR = "current";
    private static final String LEGACY_INDEX = "current.txt";
    private static final String MARKER = ".webroot-id";
    private static final String MANIFEST = ".webroot-manifest.tsv";
    private static final String PRESERVE_DECKS = "static/audio/decks/";
    private static final String PRESERVE_STROKES = "static/vendor/hanzi-writer-data/";
    private static final String TEMP_SUFFIX = ".kai-tmp";

    interface Listener {
        void onProgress(int percent, String detail);
    }

    private static final class Progress {
        final Listener listener;
        final long totalBytes;
        final long totalEntries;
        long doneBytes;
        long doneEntries;
        int lastPercent = -1;

        Progress(Listener listener, long totalBytes, long totalEntries) {
            this.listener = listener;
            this.totalBytes = totalBytes;
            this.totalEntries = totalEntries;
        }

        void advance(long bytes) {
            doneBytes += bytes;
            report(false);
        }

        void finishEntry() {
            doneEntries++;
            report(false);
        }

        void report(boolean force) {
            if (listener == null) {
                return;
            }
            int pct;
            if (totalBytes > 0) {
                pct = (int) Math.min(99L, doneBytes * 100L / totalBytes);
            } else if (totalEntries > 0) {
                pct = (int) Math.min(99L, doneEntries * 100L / totalEntries);
            } else {
                pct = 0;
            }
            if (force || pct != lastPercent) {
                lastPercent = pct;
                listener.onProgress(pct, "Обновление файлов…");
            }
        }
    }

    private WebRootInstaller() {
    }

    static File ensure(Context context, String webrootId, Listener listener) throws IOException {
        File base = new File(context.getFilesDir(), "kai-webroot");
        if (!base.isDirectory() && !base.mkdirs()) {
            throw new IOException("Не удалось создать папку данных: " + base);
        }
        File current = new File(base, CURRENT_DIR);
        if (isValid(current, webrootId)) {
            cleanupOtherEntries(base, current);
            if (listener != null) {
                listener.onProgress(100, "Файлы уже подготовлены");
            }
            return current;
        }

        if (!current.isDirectory()) {
            File legacy = findLegacyDir(base, current);
            if (legacy != null) {
                if (!legacy.renameTo(current)) {
                    if (!current.mkdirs()) {
                        throw new IOException("Не удалось создать папку: " + current);
                    }
                    copyTree(legacy, current);
                }
            }
        }
        if (!current.isDirectory() && !current.mkdirs()) {
            throw new IOException("Не удалось создать папку: " + current);
        }

        long[] totals = zipTotals(context);
        Progress progress = new Progress(listener, totals[0], totals[1]);
        if (listener != null) {
            listener.onProgress(1, "Обновление файлов…");
            progress.lastPercent = 1;
        }

        Map<String, long[]> manifest = readManifest(new File(current, MANIFEST));
        Map<String, long[]> newManifest = new HashMap<>();
        Set<String> seen = new HashSet<>();
        syncZip(context, current, manifest, newManifest, seen, progress);
        if (!new File(current, "templates/index.html").isFile()
                || !new File(current, "static/js/main.js").isFile()) {
            throw new IOException("В установочных файлах нет webroot.zip");
        }
        pruneStale(current, "", seen);
        writeManifest(new File(current, MANIFEST), newManifest);
        writeText(new File(current, MARKER), webrootId);
        if (!isValid(current, webrootId)) {
            throw new IOException("Не удалось подготовить файлы приложения");
        }
        cleanupOtherEntries(base, current);
        if (listener != null) {
            listener.onProgress(100, "Файлы готовы");
        }
        return current;
    }

    private static void syncZip(
            Context context,
            File current,
            Map<String, long[]> manifest,
            Map<String, long[]> newManifest,
            Set<String> seen,
            Progress progress) throws IOException {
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
                    if (entry.isDirectory()) {
                        continue;
                    }
                    File out = new File(current, name);
                    if (!isInside(current, out)) {
                        continue;
                    }
                    long entrySize = entry.getSize();
                    long entryCrc = entry.getCrc();
                    boolean known = entrySize >= 0 && entryCrc >= 0;
                    if (known && isUnchanged(out, name, entrySize, entryCrc, manifest)) {
                        newManifest.put(name, new long[]{entrySize, entryCrc});
                        seen.add(name);
                        progress.advance(entrySize);
                        progress.finishEntry();
                        continue;
                    }

                    File parent = out.getParentFile();
                    if (parent != null && !parent.isDirectory() && !parent.mkdirs()) {
                        throw new IOException("Не удалось создать папку: " + parent);
                    }
                    File tmp = new File(parent, out.getName() + TEMP_SUFFIX);
                    CRC32 crc = new CRC32();
                    long size = 0;
                    try (OutputStream os = new BufferedOutputStream(new FileOutputStream(tmp), 1 << 16)) {
                        int n;
                        while ((n = zip.read(buffer)) > 0) {
                            os.write(buffer, 0, n);
                            crc.update(buffer, 0, n);
                            size += n;
                            progress.advance(n);
                        }
                    }
                    long newCrc = crc.getValue();
                    long newSize = size;
                    boolean same = false;
                    if (out.isFile()) {
                        long[] info = fileCrcSize(out);
                        same = info[0] == newSize && info[1] == newCrc;
                    }
                    if (same) {
                        //noinspection ResultOfMethodCallIgnored
                        tmp.delete();
                    } else {
                        if (out.exists() && !out.delete()) {
                            Log.w(TAG, "Cannot delete replaced file " + out);
                        }
                        if (!tmp.renameTo(out)) {
                            copyFile(tmp, out);
                            //noinspection ResultOfMethodCallIgnored
                            tmp.delete();
                        }
                    }
                    newManifest.put(name, new long[]{newSize, newCrc});
                    seen.add(name);
                    progress.finishEntry();
                } finally {
                    zip.closeEntry();
                }
            }
        }
    }

    private static boolean isUnchanged(
            File file, String name, long entrySize, long entryCrc, Map<String, long[]> manifest) {
        if (!file.isFile() || file.length() != entrySize) {
            return false;
        }
        long[] cached = manifest.get(name);
        if (cached != null && cached[0] == entrySize && cached[1] == entryCrc) {
            return true;
        }
        long[] info = fileCrcSize(file);
        return info[0] == entrySize && info[1] == entryCrc;
    }

    private static boolean isValid(File dir, String webrootId) {
        File marker = new File(dir, MARKER);
        return dir.isDirectory()
                && new File(dir, "templates/index.html").isFile()
                && new File(dir, "static/js/main.js").isFile()
                && marker.isFile()
                && readText(marker).equals(webrootId);
    }

    private static File findLegacyDir(File base, File current) {
        File index = new File(base, LEGACY_INDEX);
        if (index.isFile()) {
            String name = readText(index).trim();
            if (!name.isEmpty() && !name.contains("/") && !name.contains("\\") && !name.contains("..")) {
                File candidate = new File(base, name);
                if (candidate.isDirectory() && !candidate.equals(current)) {
                    return candidate;
                }
            }
        }
        File[] children = base.listFiles();
        if (children != null) {
            for (File child : children) {
                if (child.isDirectory() && !child.equals(current) && !child.getName().endsWith(".tmp")) {
                    return child;
                }
            }
        }
        return null;
    }

    private static void cleanupOtherEntries(File base, File current) {
        File[] children = base.listFiles();
        if (children == null) {
            return;
        }
        for (File child : children) {
            if (!child.equals(current)) {
                deleteRecursive(child);
            }
        }
    }

    private static boolean isInside(File root, File file) {
        try {
            String rootPath = root.getCanonicalPath() + File.separator;
            return file.getCanonicalPath().startsWith(rootPath);
        } catch (IOException e) {
            return false;
        }
    }

    private static boolean isPreservedFile(String rel) {
        return rel.startsWith(PRESERVE_DECKS) || rel.startsWith(PRESERVE_STROKES);
    }

    private static boolean isPreservedDir(String relWithSlash) {
        String rel = relWithSlash.endsWith("/")
                ? relWithSlash.substring(0, relWithSlash.length() - 1)
                : relWithSlash;
        String prefix = rel + "/";
        return PRESERVE_DECKS.startsWith(prefix) || rel.startsWith(PRESERVE_DECKS)
                || PRESERVE_STROKES.startsWith(prefix) || rel.startsWith(PRESERVE_STROKES);
    }

    private static boolean isMetaFile(String rel) {
        return rel.equals(MARKER) || rel.equals(MANIFEST);
    }

    /** Deletes files of the web root that are no longer part of webroot.zip. */
    private static boolean pruneStale(File dir, String prefix, Set<String> seen) {
        File[] children = dir.listFiles();
        boolean hasEntries = false;
        if (children == null) {
            return false;
        }
        for (File child : children) {
            String rel = prefix + child.getName();
            if (child.isDirectory()) {
                boolean inner = pruneStale(child, rel + "/", seen);
                if (!inner && !isPreservedDir(rel + "/")) {
                    if (child.delete()) {
                        continue;
                    }
                }
                if (child.exists()) {
                    hasEntries = true;
                }
                continue;
            }
            if (isPreservedFile(rel) || isMetaFile(rel) || seen.contains(rel)) {
                hasEntries = true;
                continue;
            }
            if (!child.delete()) {
                hasEntries = true;
            }
        }
        return hasEntries;
    }

    private static long[] zipTotals(Context context) {
        long bytes = 0;
        long entries = 0;
        try (InputStream raw = context.getAssets().open(ASSET_ZIP);
             ZipInputStream zip = new ZipInputStream(new BufferedInputStream(raw, 1 << 16))) {
            ZipEntry entry;
            while ((entry = zip.getNextEntry()) != null) {
                if (!entry.isDirectory()) {
                    entries++;
                    if (entry.getSize() > 0) {
                        bytes += entry.getSize();
                    }
                }
                zip.closeEntry();
            }
        } catch (IOException e) {
            Log.w(TAG, "Cannot measure webroot.zip", e);
            return new long[]{0, 0};
        }
        return new long[]{bytes, entries};
    }

    private static long[] fileCrcSize(File file) {
        CRC32 crc = new CRC32();
        long size = 0;
        byte[] buffer = new byte[1 << 16];
        try (InputStream in = new BufferedInputStream(new FileInputStream(file), 1 << 16)) {
            int n;
            while ((n = in.read(buffer)) > 0) {
                crc.update(buffer, 0, n);
                size += n;
            }
        } catch (IOException e) {
            return new long[]{-1, -1};
        }
        return new long[]{size, crc.getValue()};
    }

    private static Map<String, long[]> readManifest(File file) {
        Map<String, long[]> map = new HashMap<>();
        if (!file.isFile()) {
            return map;
        }
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(new FileInputStream(file), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                int tab1 = line.indexOf('\t');
                int tab2 = tab1 < 0 ? -1 : line.indexOf('\t', tab1 + 1);
                if (tab1 <= 0 || tab2 <= tab1 + 1) {
                    continue;
                }
                try {
                    long crc = Long.parseLong(line.substring(0, tab1), 16);
                    long size = Long.parseLong(line.substring(tab1 + 1, tab2));
                    map.put(line.substring(tab2 + 1), new long[]{size, crc});
                } catch (NumberFormatException ignored) {
                    // skip corrupted manifest line; the file is verified directly
                }
            }
        } catch (IOException e) {
            Log.w(TAG, "Cannot read webroot manifest", e);
        }
        return map;
    }

    private static void writeManifest(File file, Map<String, long[]> manifest) throws IOException {
        File tmp = new File(file.getParentFile(), file.getName() + TEMP_SUFFIX);
        try (BufferedWriter writer = new BufferedWriter(
                new OutputStreamWriter(new FileOutputStream(tmp), StandardCharsets.UTF_8))) {
            for (Map.Entry<String, long[]> item : manifest.entrySet()) {
                long[] value = item.getValue();
                writer.write(Long.toHexString(value[1]));
                writer.write('\t');
                writer.write(Long.toString(value[0]));
                writer.write('\t');
                writer.write(item.getKey());
                writer.write('\n');
            }
        }
        if (file.exists() && !file.delete()) {
            Log.w(TAG, "Cannot replace webroot manifest");
        }
        if (!tmp.renameTo(file)) {
            copyFile(tmp, file);
            //noinspection ResultOfMethodCallIgnored
            tmp.delete();
        }
    }

    private static void copyTree(File src, File dst) throws IOException {
        if (src.isDirectory()) {
            if (!dst.isDirectory() && !dst.mkdirs()) {
                throw new IOException("Не удалось создать папку: " + dst);
            }
            File[] children = src.listFiles();
            if (children != null) {
                for (File child : children) {
                    copyTree(child, new File(dst, child.getName()));
                }
            }
            return;
        }
        copyFile(src, dst);
    }

    private static void copyFile(File src, File dst) throws IOException {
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
