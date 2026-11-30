package com.hicsh10.carnews;

import android.Manifest;
import android.app.Activity;
import android.app.NotificationManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.View;
import android.view.Window;
import android.view.WindowInsetsController;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

/** 뉴스 화면(웹 화면 재사용) + 알림 권한 요청 + 8시 알람 예약. */
public class MainActivity extends Activity {
    private WebView web;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        web = new WebView(this);
        setContentView(web);
        applyBars(isSystemNight());

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        web.addJavascriptInterface(new Bridge(), "Android");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                // 기사 링크는 휴대폰 기본 브라우저에서 원문으로 열기
                Uri u = req.getUrl();
                if ("about".equals(u.getScheme()) || "data".equals(u.getScheme())) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, u));
                } catch (Exception ignored) {
                }
                return true;
            }
        });
        loadPage();

        if (Build.VERSION.SDK_INT >= 33 && NewsAlarm.isEnabled(this)
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
        NewsAlarm.schedule(this);
    }

    /** 최신 화면을 GitHub에서 받고, 실패하면 앱에 들어 있는 화면을 사용. */
    private void loadPage() {
        new Thread(() -> {
            String html;
            try {
                // 4초 안에 못 받으면 앱에 들어 있는 화면으로 바로 시작
                html = Notifier.httpGet(NewsAlarm.RAW_BASE + "index.html?t=" + System.currentTimeMillis(), 4000);
                if (!html.contains("자동차 뉴스")) throw new IllegalStateException("bad page");
            } catch (Exception e) {
                html = readAsset("index.html");
            }
            final String page = html;
            runOnUiThread(() -> web.loadDataWithBaseURL(NewsAlarm.RAW_BASE, page, "text/html", "UTF-8", null));
        }).start();
    }

    private String readAsset(String name) {
        try (InputStream in = getAssets().open(name)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        } catch (Exception e) {
            return "<meta charset='utf-8'><p style='font-family:sans-serif;padding:24px'>화면을 불러오지 못했습니다. 인터넷 연결을 확인해 주세요.</p>";
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) web.evaluateJavascript("window.appResumed && window.appResumed()", null);
    }

    /** 뒤로가기: 설정 화면이 열려 있으면 먼저 닫고, 아니면 앱 종료. */
    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (web == null) {
            defaultBack();
            return;
        }
        web.evaluateJavascript("(window.handleBack && window.handleBack()) ? 'y' : 'n'", v -> {
            if ("\"y\"".equals(v)) return;
            if (web.canGoBack()) web.goBack();
            else defaultBack();
        });
    }

    @SuppressWarnings("deprecation")
    private void defaultBack() {
        super.onBackPressed();
    }

    private boolean isSystemNight() {
        int mode = getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK;
        return mode == Configuration.UI_MODE_NIGHT_YES;
    }

    /**
     * 상태 바·하단 바 색을 화면 테마에 맞춤.
     * 밝은 화면에서는 뒤로가기·홈 버튼을 어둡게 그려 흰 배경에 묻히지 않게 함.
     */
    @SuppressWarnings("deprecation")
    void applyBars(boolean dark) {
        Window w = getWindow();
        int bg = dark ? 0xFF0B0F15 : 0xFFF4F5F7;
        int nav = dark ? 0xFF0B0F15 : (Build.VERSION.SDK_INT >= 27 ? 0xFFFFFFFF : 0xFF14181F);
        w.setStatusBarColor(bg);
        w.setNavigationBarColor(nav);
        if (Build.VERSION.SDK_INT >= 28) w.setNavigationBarDividerColor(dark ? 0xFF252D39 : 0xFFD7DBE0);
        if (web != null) web.setBackgroundColor(bg);
        boolean lightNav = !dark && Build.VERSION.SDK_INT >= 27;
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController c = w.getInsetsController();
            if (c != null) {
                int mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                int val = (dark ? 0 : WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS)
                        | (lightNav ? WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS : 0);
                c.setSystemBarsAppearance(val, mask);
            }
        } else {
            View d = w.getDecorView();
            int f = d.getSystemUiVisibility();
            f = dark ? f & ~View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR : f | View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            if (Build.VERSION.SDK_INT >= 26) {
                f = lightNav ? f | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR : f & ~View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            }
            d.setSystemUiVisibility(f);
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (web != null) web.evaluateJavascript("window.appResumed && window.appResumed()", null);
    }

    private boolean systemAllowed() {
        NotificationManager nm = getSystemService(NotificationManager.class);
        return nm != null && nm.areNotificationsEnabled();
    }

    /** 화면(JavaScript)에서 부르는 기능. */
    class Bridge {
        @JavascriptInterface
        public void testNotify() {
            new Thread(() -> Notifier.showNews(getApplicationContext(), true)).start();
        }

        /** 이 앱의 아침 알림 켜짐 여부(사용자 설정). */
        @JavascriptInterface
        public boolean isNotifyEnabled() {
            return NewsAlarm.isEnabled(getApplicationContext());
        }

        @JavascriptInterface
        public void setNotifyEnabled(boolean on) {
            NewsAlarm.setEnabled(getApplicationContext(), on);
            if (on && Build.VERSION.SDK_INT >= 33
                    && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                runOnUiThread(() -> requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1));
            }
        }

        /** 휴대폰 설정에서 이 앱의 알림이 허용돼 있는지. */
        @JavascriptInterface
        public boolean systemNotificationsAllowed() {
            return systemAllowed();
        }

        @JavascriptInterface
        public boolean isNightMode() {
            int mode = getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK;
            return mode == Configuration.UI_MODE_NIGHT_YES;
        }

        @JavascriptInterface
        public String appVersion() {
            try {
                return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
            } catch (Exception e) {
                return "";
            }
        }

        /** 화면 테마(다크/밝게)에 맞춰 상태 바·하단 바 색 변경. */
        @JavascriptInterface
        public void setBarTheme(boolean dark) {
            runOnUiThread(() -> applyBars(dark));
        }

        /** 휴대폰 공유 창(카카오톡·문자 등)으로 기사 보내기. */
        @JavascriptInterface
        public void share(String title, String url) {
            Intent send = new Intent(Intent.ACTION_SEND)
                    .setType("text/plain")
                    .putExtra(Intent.EXTRA_SUBJECT, title)
                    .putExtra(Intent.EXTRA_TEXT, "[승용본부 자동차 뉴스]\n" + title + "\n" + url);
            runOnUiThread(() -> startActivity(Intent.createChooser(send, "기사 공유")));
        }

        /** 화면 설정·보관함을 앱 안에 저장 (앱을 지우기 전까지 유지). */
        @JavascriptInterface
        public String getPref(String key) {
            return getSharedPreferences("webstore", MODE_PRIVATE).getString(key, null);
        }

        @JavascriptInterface
        public void setPref(String key, String value) {
            getSharedPreferences("webstore", MODE_PRIVATE).edit().putString(key, value).apply();
        }

        // 이전 화면과의 호환용
        @JavascriptInterface
        public boolean notificationsEnabled() {
            return systemAllowed() && NewsAlarm.isEnabled(getApplicationContext());
        }

        @JavascriptInterface
        public String alarmTime() {
            return String.format("%d:%02d", NewsAlarm.HOUR, NewsAlarm.MINUTE);
        }

        @JavascriptInterface
        public void openNotificationSettings() {
            Intent i = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName());
            runOnUiThread(() -> startActivity(i));
        }
    }
}
