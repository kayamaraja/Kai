package site.kai.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.core.content.FileProvider;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Kai offline Android app: runs the bundled Python/Flask backend locally
 * (Chaquopy) and shows the interface in a WebView.  No internet connection is
 * needed; the web root and all audio are extracted from the APK on first run.
 */
public class MainActivity extends Activity {
    private static final String TAG = "Kai";
    private static final int BG_COLOR = 0xFF161616;
    private static final int REQ_FILE_CHOOSER = 1001;
    private static final int REQ_STORAGE = 1002;
    // target=_blank links (for example «Найти на zhonga.ru») must navigate in
    // this WebView so shouldOverrideUrlLoading can hand external hosts to the
    // phone browser even on WebView builds where new windows are disabled.
    private static final String EXTERNAL_LINKS_JS =
            "(function(){"
            + "if(window.__kaiAndroidLinks)return;window.__kaiAndroidLinks=true;"
            + "document.addEventListener('click',function(e){"
            + "var t=e.target;var a=t&&t.closest?t.closest('a[href]'):null;"
            + "if(!a)return;"
            + "var target=(a.getAttribute('target')||'').toLowerCase();"
            + "if(target==='_blank'){e.preventDefault();window.location.href=a.href;}"
            + "},true);"
            + "})();";

    private WebView webView;
    private View loadingPanel;
    private TextView loadingTitle;
    private TextView loadingDetail;
    private ProgressBar loadingBar;
    private Button retryButton;
    private ValueCallback<Uri[]> filePathCallback;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private volatile int serverPort = 0;
    private volatile boolean starting = false;
    private volatile boolean destroyed = false;
    private PyObject kaiModule;

    private String pendingDownloadUrl;
    private String pendingDownloadUserAgent;
    private String pendingDownloadContentDisposition;
    private String pendingDownloadMime;
    private String pendingInstallApk;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(BG_COLOR);
        getWindow().setNavigationBarColor(BG_COLOR);
        setContentView(R.layout.activity_main);

        loadingPanel = findViewById(R.id.loading_panel);
        loadingTitle = findViewById(R.id.loading_title);
        loadingDetail = findViewById(R.id.loading_detail);
        loadingBar = findViewById(R.id.loading_bar);
        retryButton = findViewById(R.id.retry_button);
        retryButton.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                startKai();
            }
        });

        webView = new WebView(this);
        webView.setBackgroundColor(BG_COLOR);
        webView.setVisibility(View.GONE);
        FrameLayout root = findViewById(R.id.root);
        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        configureWebView();
        startKai();
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void configureWebView() {
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(true);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setSupportZoom(true);
        settings.setBuiltInZoomControls(true);
        settings.setDisplayZoomControls(false);
        settings.setUseWideViewPort(true);
        settings.setLoadWithOverviewMode(true);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        settings.setSupportMultipleWindows(false);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setUserAgentString(settings.getUserAgentString() + " KaiAndroid/" + BuildConfig.VERSION_NAME);

        CookieManager.getInstance().setAcceptCookie(true);

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return handleNavigation(view, request == null ? null : request.getUrl());
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                // Wait for onPageFinished before hiding the loading screen.
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (url != null && isLocalUrl(url)) {
                    view.evaluateJavascript(EXTERNAL_LINKS_JS, null);
                    loadingPanel.setVisibility(View.GONE);
                    view.setVisibility(View.VISIBLE);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    showLoadError(error != null ? String.valueOf(error.getDescription()) : null);
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse errorResponse) {
                if (request != null && request.isForMainFrame()
                        && errorResponse != null && errorResponse.getStatusCode() >= 500) {
                    showLoadError("HTTP " + errorResponse.getStatusCode());
                }
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                destroyWebView();
                if (!destroyed) {
                    recreate();
                }
                return true;
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (filePathCallback != null) {
                    filePathCallback.onReceiveValue(null);
                }
                filePathCallback = callback;
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("*/*");
                try {
                    startActivityForResult(Intent.createChooser(intent, getString(R.string.choose_file)), REQ_FILE_CHOOSER);
                    return true;
                } catch (ActivityNotFoundException e) {
                    filePathCallback = null;
                    callback.onReceiveValue(null);
                    return false;
                }
            }
        });

        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition, String mimetype, long contentLength) {
                requestDownload(url, userAgent, contentDisposition, mimetype);
            }
        });

        webView.addJavascriptInterface(new UpdateBridge(), "KaiAndroid");
    }

    /** JS bridge (window.KaiAndroid) for installing an in-app update APK. */
    private class UpdateBridge {
        @JavascriptInterface
        public void installApk(final String fileName) {
            mainHandler.post(new Runnable() {
                @Override
                public void run() {
                    if (destroyed) {
                        return;
                    }
                    try {
                        File dir = new File(getFilesDir(), "kai/updates");
                        File apk = resolveUpdateApk(dir, fileName);
                        if (apk == null) {
                            Toast.makeText(MainActivity.this, R.string.update_missing, Toast.LENGTH_LONG).show();
                            return;
                        }
                        if (Build.VERSION.SDK_INT >= 26 && !getPackageManager().canRequestPackageInstalls()) {
                            pendingInstallApk = apk.getAbsolutePath();
                            Toast.makeText(MainActivity.this, R.string.update_permission, Toast.LENGTH_LONG).show();
                            try {
                                Intent intent = new Intent(
                                        Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                        Uri.parse("package:" + getPackageName()));
                                startActivity(intent);
                            } catch (ActivityNotFoundException e) {
                                Log.e(TAG, "Cannot open install permission settings", e);
                            }
                            return;
                        }
                        startApkInstaller(apk);
                    } catch (Exception e) {
                        Log.e(TAG, "Cannot install update APK", e);
                        Toast.makeText(MainActivity.this, R.string.update_failed, Toast.LENGTH_LONG).show();
                    }
                }
            });
        }

        @JavascriptInterface
        public void openUrl(final String url) {
            mainHandler.post(new Runnable() {
                @Override
                public void run() {
                    if (destroyed || url == null) {
                        return;
                    }
                    if (url.startsWith("https://") || url.startsWith("http://")) {
                        openExternal(Uri.parse(url));
                    }
                }
            });
        }
    }

    private static File resolveUpdateApk(File dir, String fileName) {
        if (dir == null || !dir.isDirectory()) {
            return null;
        }
        if (fileName != null) {
            String name = fileName.trim();
            boolean safe = !name.isEmpty()
                    && !name.contains("/")
                    && !name.contains("\\")
                    && !name.contains("..")
                    && name.toLowerCase(Locale.ROOT).endsWith(".apk");
            if (safe) {
                File direct = new File(dir, name);
                if (direct.isFile()) {
                    return direct;
                }
            }
        }
        File[] files = dir.listFiles();
        File newest = null;
        if (files != null) {
            for (File file : files) {
                if (file.isFile()
                        && file.getName().toLowerCase(Locale.ROOT).endsWith(".apk")
                        && (newest == null || file.lastModified() > newest.lastModified())) {
                    newest = file;
                }
            }
        }
        return newest;
    }

    private void startApkInstaller(File apk) {
        Uri uri = FileProvider.getUriForFile(this, getPackageName() + ".fileprovider", apk);
        Intent intent = new Intent(Intent.ACTION_VIEW);
        intent.setDataAndType(uri, "application/vnd.android.package-archive");
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            startActivity(intent);
        } catch (ActivityNotFoundException e) {
            Log.e(TAG, "No package installer available", e);
            Toast.makeText(this, R.string.update_failed, Toast.LENGTH_LONG).show();
        }
    }

    private void startKai() {
        if (destroyed || starting) {
            return;
        }
        starting = true;
        webView.setVisibility(View.GONE);
        loadingPanel.setVisibility(View.VISIBLE);
        retryButton.setVisibility(View.GONE);
        loadingTitle.setText(R.string.loading_title);
        loadingDetail.setText(R.string.loading_prepare);
        loadingBar.setVisibility(View.VISIBLE);
        loadingBar.setIndeterminate(true);
        loadingBar.setProgress(0);

        executor.execute(new Runnable() {
            @Override
            public void run() {
                try {
                    cleanupOldUpdatesIfNeeded();
                    File webroot = WebRootInstaller.ensure(
                            getApplicationContext(),
                            BuildConfig.KAI_WEBROOT_ID,
                            new WebRootInstaller.Listener() {
                                @Override
                                public void onProgress(final int percent, final String detail) {
                                    mainHandler.post(new Runnable() {
                                        @Override
                                        public void run() {
                                            if (destroyed) {
                                                return;
                                            }
                                            loadingTitle.setText(R.string.loading_files);
                                            loadingBar.setIndeterminate(false);
                                            loadingBar.setProgress(percent);
                                            loadingDetail.setText(detail + " " + percent + "%");
                                        }
                                    });
                                }
                            });
                    mainHandler.post(new Runnable() {
                        @Override
                        public void run() {
                            if (destroyed) {
                                return;
                            }
                            loadingTitle.setText(R.string.loading_start);
                            loadingBar.setIndeterminate(true);
                            loadingDetail.setText(R.string.loading_database);
                        }
                    });
                    final int port = startPython(webroot);
                    if (destroyed) {
                        stopPython();
                        return;
                    }
                    serverPort = port;
                    mainHandler.post(new Runnable() {
                        @Override
                        public void run() {
                            if (destroyed) {
                                return;
                            }
                            starting = false;
                            loadingTitle.setText(R.string.loading_ui);
                            loadingDetail.setText(R.string.loading_ui_detail);
                            webView.loadUrl("http://127.0.0.1:" + port + "/");
                        }
                    });
                } catch (final Throwable t) {
                    Log.e(TAG, "Kai startup failed", t);
                    mainHandler.post(new Runnable() {
                        @Override
                        public void run() {
                            if (destroyed) {
                                return;
                            }
                            starting = false;
                            stopPython();
                            showStartupError(t);
                        }
                    });
                }
            }
        });
    }

    private synchronized int startPython(File webroot) throws Exception {
        stopPython();
        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(getApplicationContext()));
        }
        File dbDir = new File(getFilesDir(), "kai");
        if (!dbDir.isDirectory() && !dbDir.mkdirs()) {
            throw new IllegalStateException("Не удалось создать папку базы данных: " + dbDir);
        }
        File db = new File(dbDir, "app.db");
        Python python = Python.getInstance();
        PyObject module = python.getModule("android_entry");
        String apkPath = getApplicationInfo() != null && getApplicationInfo().sourceDir != null
                ? getApplicationInfo().sourceDir : "";
        PyObject port = module.callAttr(
                "start", webroot.getAbsolutePath(), db.getAbsolutePath(),
                BuildConfig.VERSION_NAME, apkPath);
        kaiModule = module;
        return port.toInt();
    }

    /**
     * Deletes update downloads (full APK, delta patch, partial files) left by
     * the previous app version after Android has installed a new one.  The
     * marker stores the version that already cleaned the folder, so downloads
     * of the currently running version are kept until they are installed.
     */
    private void cleanupOldUpdatesIfNeeded() {
        File dir = new File(getFilesDir(), "kai/updates");
        if (!dir.isDirectory()) {
            return;
        }
        File marker = new File(dir, ".clean-version");
        String current = BuildConfig.VERSION_NAME;
        String previous = marker.isFile() ? readSmallText(marker).trim() : "";
        if (current.equals(previous)) {
            return;
        }
        File[] children = dir.listFiles();
        if (children != null) {
            for (File child : children) {
                deleteRecursiveFile(child);
            }
        }
        try {
            if (dir.isDirectory() || dir.mkdirs()) {
                try (FileOutputStream out = new FileOutputStream(marker)) {
                    out.write(current.getBytes(StandardCharsets.UTF_8));
                }
            }
        } catch (IOException e) {
            Log.w(TAG, "Cannot write update cleanup marker", e);
        }
        Log.i(TAG, "Cleaned update files left by previous version: " + previous);
    }

    private static String readSmallText(File file) {
        try (FileInputStream in = new FileInputStream(file)) {
            byte[] data = new byte[(int) Math.min(file.length(), 4096)];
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

    private static void deleteRecursiveFile(File file) {
        if (file == null || !file.exists()) {
            return;
        }
        if (file.isDirectory()) {
            File[] children = file.listFiles();
            if (children != null) {
                for (File child : children) {
                    deleteRecursiveFile(child);
                }
            }
        }
        //noinspection ResultOfMethodCallIgnored
        file.delete();
    }

    private synchronized void stopPython() {
        PyObject module = kaiModule;
        kaiModule = null;
        if (module != null) {
            try {
                module.callAttr("stop");
            } catch (Throwable t) {
                Log.w(TAG, "Cannot stop Python server", t);
            }
        }
    }

    private void showLoadingError(String title, String detail) {
        if (destroyed) {
            return;
        }
        webView.setVisibility(View.GONE);
        loadingPanel.setVisibility(View.VISIBLE);
        loadingTitle.setText(title);
        loadingDetail.setText(detail);
        loadingBar.setVisibility(View.GONE);
        retryButton.setVisibility(View.VISIBLE);
    }

    private void showStartupError(Throwable t) {
        String message = t.getMessage();
        if (message == null || message.trim().isEmpty()) {
            message = t.getClass().getSimpleName();
        }
        showLoadingError(getString(R.string.error_title), getString(R.string.error_detail, message));
    }

    private void showLoadError(String reason) {
        String suffix = reason == null || reason.trim().isEmpty() ? "" : " (" + reason + ")";
        showLoadingError(getString(R.string.error_title), getString(R.string.error_webview, suffix));
    }

    private boolean isLocalUri(Uri uri) {
        if (uri == null) {
            return false;
        }
        String scheme = uri.getScheme();
        return scheme != null
                && scheme.equalsIgnoreCase("http")
                && "127.0.0.1".equals(uri.getHost())
                && uri.getPort() == serverPort;
    }

    private boolean isLocalUrl(String url) {
        try {
            return isLocalUri(Uri.parse(url));
        } catch (Exception e) {
            return false;
        }
    }

    private boolean handleNavigation(WebView view, Uri uri) {
        if (uri == null) {
            return false;
        }
        String scheme = uri.getScheme();
        if (scheme == null) {
            return false;
        }
        scheme = scheme.toLowerCase(Locale.ROOT);
        if (scheme.equals("about") || scheme.equals("javascript")
                || scheme.equals("data") || scheme.equals("blob")) {
            return false;
        }
        if (isLocalUri(uri)) {
            return false;
        }
        if (scheme.equals("http") || scheme.equals("https")) {
            openExternal(uri);
            return true;
        }
        if (scheme.equals("file") || scheme.equals("content")) {
            return true;
        }
        openExternal(uri);
        return true;
    }

    private void openExternal(Uri uri) {
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, uri);
            intent.addCategory(Intent.CATEGORY_BROWSABLE);
            startActivity(intent);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, R.string.no_handler, Toast.LENGTH_SHORT).show();
        }
    }

    private void requestDownload(String url, String userAgent, String contentDisposition, String mimetype) {
        if (url == null) {
            return;
        }
        if (Build.VERSION.SDK_INT <= 28
                && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            pendingDownloadUrl = url;
            pendingDownloadUserAgent = userAgent;
            pendingDownloadContentDisposition = contentDisposition;
            pendingDownloadMime = mimetype;
            requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, REQ_STORAGE);
            return;
        }
        startDownload(url, userAgent, contentDisposition, mimetype);
    }

    private void startDownload(String url, String userAgent, String contentDisposition, String mimetype) {
        Uri uri = Uri.parse(url);
        String scheme = uri.getScheme();
        if (scheme == null || (!scheme.equalsIgnoreCase("http") && !scheme.equalsIgnoreCase("https"))) {
            openExternal(uri);
            return;
        }
        String fileName = downloadFileName(contentDisposition, url, mimetype);
        try {
            DownloadManager.Request request = new DownloadManager.Request(uri);
            if (mimetype != null) {
                request.setMimeType(mimetype);
            }
            if (userAgent != null) {
                request.addRequestHeader("User-Agent", userAgent);
            }
            String cookies = CookieManager.getInstance().getCookie(url);
            if (cookies != null) {
                request.addRequestHeader("Cookie", cookies);
            }
            request.setTitle(fileName);
            request.setDescription(getString(R.string.app_name));
            request.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            request.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "Kai/" + fileName);
            DownloadManager manager = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
            if (manager != null) {
                manager.enqueue(request);
                Toast.makeText(this, getString(R.string.download_started, fileName), Toast.LENGTH_LONG).show();
                return;
            }
        } catch (Exception e) {
            Log.w(TAG, "DownloadManager failed; opening in browser", e);
        }
        openExternal(uri);
    }

    private static String downloadFileName(String contentDisposition, String url, String mimeType) {
        String name = null;
        if (contentDisposition != null) {
            Matcher star = Pattern
                    .compile("filename\\*\\s*=\\s*(?:UTF-8|utf-8)''([^;]+)", Pattern.CASE_INSENSITIVE)
                    .matcher(contentDisposition);
            if (star.find()) {
                try {
                    name = URLDecoder.decode(star.group(1).trim().replace("\"", ""), "UTF-8");
                } catch (Exception ignored) {
                    name = null;
                }
            }
            if (name == null) {
                Matcher plain = Pattern
                        .compile("filename\\s*=\\s*\"?([^\";]+)\"?", Pattern.CASE_INSENSITIVE)
                        .matcher(contentDisposition);
                if (plain.find()) {
                    name = plain.group(1).trim();
                }
            }
        }
        if (name == null || name.isEmpty() || name.equals("download")) {
            String guessed = URLUtil.guessFileName(url, contentDisposition, mimeType);
            if (guessed != null && !guessed.isEmpty()) {
                name = guessed;
            }
        }
        if (name == null || name.isEmpty()) {
            name = "kai-export.bin";
        }
        name = name.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", "_");
        if (name.equals(".") || name.equals("..")) {
            name = "kai-export.bin";
        }
        return name;
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQ_STORAGE) {
            return;
        }
        String url = pendingDownloadUrl;
        String ua = pendingDownloadUserAgent;
        String disposition = pendingDownloadContentDisposition;
        String mime = pendingDownloadMime;
        pendingDownloadUrl = null;
        pendingDownloadUserAgent = null;
        pendingDownloadContentDisposition = null;
        pendingDownloadMime = null;
        if (url == null) {
            return;
        }
        if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            startDownload(url, ua, disposition, mime);
        } else {
            Toast.makeText(this, R.string.storage_permission, Toast.LENGTH_LONG).show();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode != REQ_FILE_CHOOSER) {
            super.onActivityResult(requestCode, resultCode, data);
            return;
        }
        if (filePathCallback == null) {
            return;
        }
        Uri[] results = null;
        if (resultCode == RESULT_OK && data != null) {
            if (data.getClipData() != null) {
                int count = data.getClipData().getItemCount();
                ArrayList<Uri> uris = new ArrayList<>();
                for (int i = 0; i < count; i++) {
                    Uri item = data.getClipData().getItemAt(i).getUri();
                    if (item != null) {
                        uris.add(item);
                    }
                }
                if (!uris.isEmpty()) {
                    results = uris.toArray(new Uri[0]);
                }
            } else if (data.getData() != null) {
                results = new Uri[]{data.getData()};
            }
        }
        filePathCallback.onReceiveValue(results);
        filePathCallback = null;
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.getVisibility() == View.VISIBLE && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (webView != null) {
            webView.onPause();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) {
            webView.onResume();
        }
        if (pendingInstallApk != null && !destroyed) {
            boolean allowed = Build.VERSION.SDK_INT < 26 || getPackageManager().canRequestPackageInstalls();
            if (allowed) {
                String path = pendingInstallApk;
                pendingInstallApk = null;
                File apk = new File(path);
                if (apk.isFile()) {
                    try {
                        startApkInstaller(apk);
                    } catch (Exception e) {
                        Log.e(TAG, "Cannot install update APK after permission", e);
                        Toast.makeText(this, R.string.update_failed, Toast.LENGTH_LONG).show();
                    }
                }
            }
        }
    }

    private void destroyWebView() {
        if (webView != null) {
            ViewGroup parent = (ViewGroup) webView.getParent();
            if (parent != null) {
                parent.removeView(webView);
            }
            webView.stopLoading();
            webView.setWebChromeClient(null);
            webView.setDownloadListener(null);
            webView.destroy();
            webView = null;
        }
    }

    @Override
    protected void onDestroy() {
        destroyed = true;
        stopPython();
        executor.shutdownNow();
        if (filePathCallback != null) {
            filePathCallback.onReceiveValue(null);
            filePathCallback = null;
        }
        destroyWebView();
        super.onDestroy();
    }
}
