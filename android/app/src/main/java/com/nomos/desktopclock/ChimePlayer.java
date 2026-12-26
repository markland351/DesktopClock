package com.nomos.desktopclock;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.speech.tts.TextToSpeech;

import java.time.LocalDateTime;
import java.util.Locale;

/** 语音报时（Android TTS）+ 三音上行钟声兜底（assets 内预生成 chime.wav）。 */
final class ChimePlayer {
    private final Context context;
    private TextToSpeech tts;
    private boolean ttsReady = false;
    private boolean ttsLangOk = false;
    private MediaPlayer player;
    private int utteranceId = 0;

    ChimePlayer(Context context) {
        this.context = context.getApplicationContext();
        try {
            tts = new TextToSpeech(this.context, status -> {
                if (status == TextToSpeech.SUCCESS && tts != null) {
                    // 简体中文优先，其次任意中文变体，最后退回系统默认语言
                    ttsLangOk = trySetLanguage(tts);
                    tts.setSpeechRate(1.0f);
                    ttsReady = true;
                }
            });
        } catch (Exception e) {
            tts = null;
        }
    }

    private static boolean trySetLanguage(TextToSpeech engine) {
        for (Locale locale : new Locale[]{
                Locale.SIMPLIFIED_CHINESE, Locale.CHINESE, Locale.TAIWAN, Locale.getDefault()}) {
            try {
                int r = engine.setLanguage(locale);
                if (r != TextToSpeech.LANG_MISSING_DATA && r != TextToSpeech.LANG_NOT_SUPPORTED) {
                    return true;
                }
            } catch (Exception ignored) {
            }
        }
        return false;
    }

    /** 有可用语音包就说话，否则敲钟。 */
    void announce(String text) {
        if (ttsReady && ttsLangOk && tts != null) {
            try {
                AudioAttributes attrs = new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build();
                tts.setAudioAttributes(attrs);
                int res = tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "clock" + (++utteranceId));
                if (res == TextToSpeech.SUCCESS) {
                    return;
                }
            } catch (Exception ignored) {
            }
        }
        playChime();
    }

    void playChime() {
        try {
            if (player != null) {
                try {
                    player.release();
                } catch (Exception ignored) {
                }
                player = null;
            }
            MediaPlayer mp = MediaPlayer.create(context, R.raw.chime);
            if (mp == null) {
                return;
            }
            AudioAttributes attrs = new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ALARM)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build();
            mp.setAudioAttributes(attrs);
            mp.setOnCompletionListener(m -> {
                try {
                    m.release();
                } catch (Exception ignored) {
                }
                if (player == m) {
                    player = null;
                }
            });
            player = mp;
            mp.start();
        } catch (Exception ignored) {
        }
    }

    void release() {
        try {
            if (tts != null) {
                tts.stop();
                tts.shutdown();
            }
        } catch (Exception ignored) {
        }
        tts = null;
        ttsReady = false;
        ttsLangOk = false;
        try {
            if (player != null) {
                player.release();
            }
        } catch (Exception ignored) {
        }
        player = null;
    }

    static String buildSpeechText(LocalDateTime dt, boolean isHourly) {
        int h = dt.getHour();
        int m = dt.getMinute();
        String period;
        String hStr;
        if (h == 0) {
            period = "";
            hStr = "零";
        } else if (h <= 5) {
            period = "凌晨";
            hStr = h == 2 ? "两" : String.valueOf(h);
        } else if (h <= 8) {
            period = "早上";
            hStr = String.valueOf(h);
        } else if (h <= 11) {
            period = "上午";
            hStr = String.valueOf(h);
        } else if (h == 12) {
            period = "中午";
            hStr = "12";
        } else if (h <= 17) {
            int h12 = h - 12;
            period = "下午";
            hStr = h12 == 2 ? "两" : String.valueOf(h12);
        } else {
            int h12 = h - 12;
            period = "晚上";
            hStr = String.valueOf(h12);
        }

        if (isHourly || m == 0) {
            return "现在是北京时间，" + period + hStr + "点整。";
        }
        if (m < 10) {
            return "现在是北京时间，" + period + hStr + "点零" + m + "分。";
        }
        return "现在是北京时间，" + period + hStr + "点" + m + "分。";
    }
}
