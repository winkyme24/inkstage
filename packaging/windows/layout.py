"""Names shown to authors in the unpacked Windows package."""

START = "启动墨台 (Start Inkstage).cmd"
BACKUP = "备份作品 (Back up).cmd"
RESTORE = "恢复墨台 (Restore Inkstage).cmd"
RESET = "重设启动密码 (Reset start password).cmd"
PROXY = "设置模型代理 (Set model proxy).cmd"
README_EN = "使用说明 (Read me - English).txt"
README_ZH = "使用说明 (Read me - 简体中文).txt"
BUILD = "版本信息 (Build).txt"
METADATA = "inkstage-package.json"
PAYLOAD_PREFIX = "build-"
ENTRIES = {
    "start": START,
    "backup": BACKUP,
    "restore": RESTORE,
    "reset": RESET,
    "proxy": PROXY,
}

FILES = {
    "Start Inkstage.cmd": START,
    "Back up.cmd": BACKUP,
    "Restore Inkstage.cmd": RESTORE,
    "Reset password.cmd": RESET,
    "Set model proxy.cmd": PROXY,
    "Read me.txt": README_EN,
    "Read me.zh-CN.txt": README_ZH,
}
