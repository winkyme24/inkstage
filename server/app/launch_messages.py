import ctypes
import locale
import sys

MESSAGES = {
    "en": {
        "help": (
            "Start Inkstage or manage its local data.\n"
            "  python -m app.launch [start] [--no-browser]\n"
            "  python -m app.launch backup --to FOLDER [--include-key]\n"
            "  python -m app.launch reset-password\n"
            "  python -m app.launch cli COMMAND [ARGS]"
        ),
        "arguments": "Invalid command arguments. Use --help for usage.",
        "config": "The launcher configuration is invalid.",
        "data": "The home or data folder cannot be prepared.",
        "web": "The web folder must contain a readable index.html.",
        "new_key": "A new master key was created.",
        "lost_key": (
            "The master key file was missing and a new one was created. "
            "Your projects are intact. "
            "Add your previous model keys again in Model keys."
        ),
        "bad_key_file": (
            "Cannot use {path}. Fix access to the file or move it aside "
            "before starting again."
        ),
        "bad_key_env": "The configured master keys are invalid.",
        "origins": "The configured allowed origins differ from the public URL.",
        "cookies": "The secure-cookie setting disagrees with the public URL.",
        "network": (
            "Inkstage is listening beyond this computer. "
            "Put TLS and login rate limiting in front of it."
        ),
        "port": "Another program is using port {old}. Use {new} from now on? [y/N] ",
        "bind": "The configured address could not be opened.",
        "fixed_port": "Port {port} is in use. Change the port or public URL.",
        "starting": "Inkstage is already starting or stopping. Try again shortly.",
        "running": "Inkstage is already running at {url}.",
        "ready": (
            "Inkstage is open at {url} with data in {data}. "
            "Keep this window open or close it to stop. "
            "Use Back up to save a copy elsewhere."
        ),
        "browser": "The browser could not open. Start Inkstage again to retry.",
        "startup": "Inkstage could not start. Check its configuration and database.",
        "sqlite": "Select a file-backed SQLite database for the launcher.",
        "newer": (
            "The database schema is newer than this program or is unrecognized. "
            "Use the newer program or restore the backup made before the upgrade."
        ),
        "migration": "The database migration failed.",
        "migration_copy": "The database migration failed. The copy is at {path}.",
        "backup_ok": "A verified database backup was written to {path}.",
        "backup_failed": "Inkstage could not write or verify the backup.",
        "backup_missing": "There is no SQLite database to back up.",
        "backup_postgres": "Use pg_dump to back up the PostgreSQL database.",
        "postgres_migration": (
            "Back up PostgreSQL with pg_dump and run the server migrations "
            "before starting."
        ),
        "backup_key": "This copy includes master keys that can unlock model keys.",
        "prune": "Some older backups could not be removed.",
        "no_admin": "There is no administrator account to reset.",
        "password": "New administrator password: ",
        "password_invalid": "Enter a valid password with at least 10 characters.",
        "password_terminal": "Use a terminal that can accept a hidden password.",
        "reset_ok": "The administrator password was reset.",
        "reset_failed": "The administrator password could not be reset.",
    },
    "zh": {
        "help": (
            "启动墨台或管理本地数据。\n"
            "  python -m app.launch [start] [--no-browser]\n"
            "  python -m app.launch backup --to 目录 [--include-key]\n"
            "  python -m app.launch reset-password\n"
            "  python -m app.launch cli 命令 [参数]"
        ),
        "arguments": "命令参数无效。请使用 --help 查看用法。",
        "config": "启动配置无效。",
        "data": "无法准备主目录或数据目录。",
        "web": "网页目录中必须有可读取的 index.html。",
        "new_key": "已创建新的主密钥。",
        "lost_key": (
            "主密钥文件缺失，已创建新密钥。作品仍可使用。"
            "请在「模型密钥」中重新添加以前保存的密钥。"
        ),
        "bad_key_file": (
            "无法使用 {path}。请修复文件访问权限，或将文件移到别处后再启动。"
        ),
        "bad_key_env": "配置中的主密钥无效。",
        "origins": "配置的允许来源与公开网址不一致。",
        "cookies": "配置的安全 Cookie 设置与公开网址不一致。",
        "network": "墨台正在监听本机以外的连接。请在前置代理配置 TLS 和登录限流。",
        "port": "端口 {old} 正被其他程序使用。以后改用 {new} 吗？[y/N] ",
        "bind": "无法监听配置的地址。",
        "fixed_port": "端口 {port} 已被占用。请修改配置中的端口或公开网址。",
        "starting": "墨台正在启动或退出。请稍后重试。",
        "running": "墨台已在 {url} 运行。",
        "ready": (
            "墨台网址为 {url}，数据位于 {data}。请保持窗口打开，关闭窗口即可停止。"
            "可使用「备份」另存副本。"
        ),
        "browser": "无法打开浏览器。请再次启动墨台以重试。",
        "startup": "墨台无法启动。请检查配置和数据库。",
        "sqlite": "请为启动器选择基于文件的 SQLite 数据库。",
        "newer": "数据库版本较新或无法识别。请使用较新的程序，或恢复升级前的备份。",
        "migration": "数据库迁移失败。",
        "migration_copy": "数据库迁移失败。备份位于 {path}。",
        "backup_ok": "已将校验通过的数据库备份写入 {path}。",
        "backup_failed": "无法写入或校验备份。",
        "backup_missing": "没有可备份的 SQLite 数据库。",
        "backup_postgres": "请使用 pg_dump 备份 PostgreSQL 数据库。",
        "postgres_migration": (
            "请先用 pg_dump 备份 PostgreSQL 并运行服务端迁移，再启动墨台。"
        ),
        "backup_key": "此备份含有主密钥，可解开已保存的模型密钥。",
        "prune": "部分较早的备份无法移除。",
        "no_admin": "没有可重置密码的管理员账号。",
        "password": "新的管理员密码：",
        "password_invalid": "请输入至少 10 个字符的有效密码。",
        "password_terminal": "请使用能够隐藏密码输入的终端。",
        "reset_ok": "管理员密码已重置。",
        "reset_failed": "无法重置管理员密码。",
    },
}


def _language() -> str:
    if sys.platform == "win32":
        language = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return "zh" if language & 0x3FF == 0x04 else "en"
    try:
        language = locale.setlocale(locale.LC_MESSAGES, "")
    except locale.Error:
        language = locale.getlocale(locale.LC_CTYPE)[0] or ""
    return "zh" if language.lower().startswith("zh") else "en"


def message(key: str, **values: object) -> str:
    return MESSAGES[_language()][key].format(**values)


def say(key: str, **values: object) -> None:
    print(message(key, **values), flush=True)


class LaunchError(Exception):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key = key
        self.values = values
