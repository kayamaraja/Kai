package site.kai.app;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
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
import android.widget.FrameLayout;
import android.widget.Toast;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.URLDecoder;
import java.util.ArrayList;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Thin Android WebView shell around the public Kai web app.
 *
 * The app itself lives at https://каи.site (punycode https://xn--80aqe.site)
 * and is served by the demo server on the PC, so the phone needs internet and
 * the PC demo (start_demo.cmd) must be running.
 */
public class MainActivity extends Activity {
    private static final String APP_HOST = "xn--80aqe.site";
    private static final String APP_HOST_UNICODE = "каи.site";
    private static final String APP_URL = "https://" + APP_HOST + "/";
    private static final int BG_COLOR = 0xFF161616;
    private static final int REQ_FILE_CHOOSER = 1001;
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
    private ValueCallback<Uri[]> filePathCallback;
    private boolean showingOffline = false;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(BG_COLOR);
        getWindow().setNavigationBarColor(BG_COLOR);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(BG_COLOR);
        webView = new WebView(this);
        webView.setBackgroundColor(BG_COLOR);
        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(root);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setAllowFileAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setSupportZoom(true);
        settings.setBuiltInZoomControls(true);
        settings.setDisplayZoomControls(false);
        settings.setUseWideViewPort(true);
        settings.setLoadWithOverviewMode(true);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        settings.setSupportMultipleWindows(false);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setUserAgentString(settings.getUserAgentString() + " KaiAndroid/1.0");

        CookieManager.getInstance().setAcceptCookie(true);

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return handleNavigation(view, request == null ? null : request.getUrl());
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                if (url != null && isAppUrl(url)) {
                    showingOffline = false;
                }
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (url != null && isAppUrl(url)) {
                    view.evaluateJavascript(EXTERNAL_LINKS_JS, null);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    showOffline(view);
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse errorResponse) {
                if (request != null && request.isForMainFrame()
                        && errorResponse != null && errorResponse.getStatusCode() >= 500) {
                    showOffline(view);
                }
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                if (webView != null) {
                    ViewGroup parent = (ViewGroup) webView.getParent();
                    if (parent != null) {
                        parent.removeView(webView);
                    }
                    webView.destroy();
                    webView = null;
                }
                recreate();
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
                startDownload(url, userAgent, contentDisposition, mimetype);
            }
        });

        webView.loadUrl(APP_URL);
    }

    private boolean isAppHost(String host) {
        if (host == null) {
            return false;
        }
        String normalized = host.toLowerCase(Locale.ROOT);
        if (normalized.startsWith("www.")) {
            normalized = normalized.substring(4);
        }
        return normalized.equals(APP_HOST) || normalized.equals(APP_HOST_UNICODE);
    }

    private boolean isAppUrl(String url) {
        Uri uri = Uri.parse(url);
        String scheme = uri.getScheme();
        return scheme != null && scheme.equalsIgnoreCase("https") && isAppHost(uri.getHost());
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
        if (scheme.equals("kai")) {
            // Offline page «Повторить» button.
            if ("retry".equals(uri.getHost())) {
                showingOffline = false;
                view.loadUrl(APP_URL);
            }
            return true;
        }
        if (scheme.equals("about") || scheme.equals("javascript") || scheme.equals("data") || scheme.equals("blob")) {
            return false;
        }
        if (scheme.equals("http") || scheme.equals("https")) {
            String host = uri.getHost();
            if (isAppHost(host)) {
                if (scheme.equals("http")) {
                    Uri httpsUri = uri.buildUpon().scheme("https").encodedAuthority(APP_HOST).build();
                    view.loadUrl(httpsUri.toString());
                    return true;
                }
                showingOffline = false;
                return false;
            }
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
            String scheme = uri.getScheme();
            if (webView != null && scheme != null
                    && (scheme.equalsIgnoreCase("http") || scheme.equalsIgnoreCase("https"))) {
                webView.loadUrl(uri.toString());
            }
        }
    }

    private void showOffline(final WebView view) {
        if (view == null || showingOffline) {
            return;
        }
        showingOffline = true;
        // Replace any error response after the current WebView callback returns.
        view.post(new Runnable() {
            @Override
            public void run() {
                if (webView != null && webView == view) {
                    view.loadDataWithBaseURL(null, readOfflineHtml(), "text/html", "UTF-8", null);
                }
            }
        });
    }

    private String readOfflineHtml() {
        try (InputStream in = getResources().openRawResource(R.raw.offline);
             ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int read;
            while ((read = in.read(buffer)) != -1) {
                out.write(buffer, 0, read);
            }
            return out.toString("UTF-8");
        } catch (Exception e) {
            return "<!DOCTYPE html><html lang=\"ru\"><head><meta charset=\"utf-8\">"
                    + "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"></head>"
                    + "<body style=\"margin:0;padding:24px;background:#1e1e1e;color:#dadada;font-family:sans-serif\">"
                    + "<h2>Нет связи с Kai</h2><p>Не удалось открыть https://каи.site. "
                    + "Запустите start_demo.cmd на ПК.</p>"
                    + "<p><a style=\"color:#b9a9ff\" href=\"kai://retry\">Повторить</a></p>"
                    + "</body></html>";
        }
    }

    private void startDownload(String url, String userAgent, String contentDisposition, String mimetype) {
        if (url == null) {
            return;
        }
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
        } catch (Exception ignored) {
            // Fall through to the browser download.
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
        if (webView != null && !showingOffline && webView.canGoBack()) {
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
    }

    @Override
    protected void onDestroy() {
        if (filePathCallback != null) {
            filePathCallback.onReceiveValue(null);
            filePathCallback = null;
        }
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
        super.onDestroy();
    }
}
