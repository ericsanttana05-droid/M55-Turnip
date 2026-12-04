#!/usr/bin/env python3
"""Remove the gameplay keep-alive service, preserving the builder and JNI ABI."""
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

root = Path(sys.argv[1]) / "android/botwrecompandroid/app/src/main"
java = root / "java/com/botwrecompandroid"
activity = java / "BOTWRecompAndroidActivity.java"
manifest = root / "AndroidManifest.xml"
service = java / "GameKeepAlive.java"

def edit(s, pairs):
    for before, after in pairs:
        if s.count(before) != 1:
            raise RuntimeError("Unexpected source anchor: " + before)
        s = s.replace(before, after)
    return s

a = edit(activity.read_text(), [["        if (gameOn) GameKeepAlive.ensure(this);  // (refused from the background earlier: asked again while the screen shows)\n",""],["        gameOn = false;\n        GameKeepAlive.stop(this);\n",""],["    // ---- the game running (runtime/platform/android.c plat_game_running, from main(): true after Play, false back on\n    // the start screen): the keep-alive foreground service (GameKeepAlive) follows. Any thread.\n    private static volatile boolean gameOn;\n\n    public static void gameRunning(boolean on) {\n        gameOn = on;\n        BOTWRecompAndroidActivity a = self;\n        if (a == null) return;\n        if (on) GameKeepAlive.ensure(a);\n        else GameKeepAlive.stop(a);\n    }","    // Keep the JNI lifecycle entry point, without starting any gameplay service.\n    public static void gameRunning(boolean on) {\n        // Android manages the activity/process normally; do not pin the game in RAM.\n    }"]])
m = edit(manifest.read_text(), [["    <!-- A foreground service while the game itself runs (GameKeepAlive): a game in the background is not the first one\n         the low-memory killer ends. The notification permission only shows its notification -->\n    <uses-permission android:name=\"android.permission.FOREGROUND_SERVICE_SPECIAL_USE\" />\n",""],["        <service\n            android:name=\".GameKeepAlive\"\n            android:foregroundServiceType=\"specialUse\"\n            android:exported=\"false\">\n            <property android:name=\"android.app.PROPERTY_SPECIAL_USE_FGS_SUBTYPE\"\n                android:value=\"A running game kept in memory while the player is in another app\" />\n        </service>\n",""]])
ns = "{http://schemas.android.com/apk/res/android}"
xml = ET.fromstring(m)
services = {node.get(ns + "name") for node in xml.findall("./application/service")}
permissions = {node.get(ns + "name") for node in xml.findall("./uses-permission")}
assert ".GameKeepAlive" not in services
assert "android.permission.FOREGROUND_SERVICE_SPECIAL_USE" not in permissions
assert ".BuildService" in services
assert "android.permission.FOREGROUND_SERVICE_DATA_SYNC" in permissions
assert "GameKeepAlive" not in a and "gameOn" not in a
assert "public static void gameRunning(boolean on)" in a
assert "BuildService.start(self);" in a and "BuildService.stop(self);" in a
assert service.is_file()
activity.write_text(a)
manifest.write_text(m)
service.unlink()
print("PASS: no gameplay keep-alive service, builder and JNI entry point preserved")
