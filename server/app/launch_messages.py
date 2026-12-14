import ctypes
import locale
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class EntryNames:
    start: str = "python -m app.launch start"
    backup: str = "python -m app.launch backup"
    restore: str = "python -m app.launch restore"
    reset: str = "python -m app.launch reset-password"
    proxy: str = "python -m app.launch set-proxy"


_SOURCE_ENTRIES = EntryNames()
_ENTRY_NAMES = ContextVar[EntryNames | None]("launcher_entry_names", default=None)


@contextmanager
def use_entry_names(entries: EntryNames | None) -> Iterator[None]:
    token = _ENTRY_NAMES.set(entries)
    try:
        yield
    finally:
        _ENTRY_NAMES.reset(token)


MESSAGES = {
    "en": {
        "help": (
            "Start Inkstage or manage its local data.\n"
            "  {start} [--no-browser] [--empty]\n"
            "  {backup} --to FOLDER [--include-key]\n"
            "  {restore} [--from COPY | --folder FOLDER]\n"
            "  {reset}\n"
            "  {proxy}"
        ),
        "arguments": "Invalid command arguments. Use --help for usage.",
        "config": "Check the settings in {path} and any INKSTAGE environment settings.",
        "config_home": "Check the Inkstage home folder and settings, then retry.",
        "data": "Cannot prepare {path}. Check free space and folder access.",
        "web": "The web folder must contain a readable index.html.",
        "new_key": "A new master key was created.",
        "setup_record_failed": (
            "Could not save the setup record at {path}. Keep your data and restart "
            "Inkstage after checking folder access."
        ),
        "lost_key": (
            "The master key file was missing and a new one was created. "
            "Your projects are intact. "
            "Add your previous model keys again in Model keys."
        ),
        "bad_key_file": (
            "Inkstage cannot use the master key file at {path}. "
            "Restore a working copy if you have one. Otherwise, move the file to a "
            "safe place and start Inkstage again. Inkstage will create a new master "
            "key. Your manuscripts will stay in place. Open Model keys and enter "
            "your model keys again."
        ),
        "bad_key_env": "The configured master keys are invalid.",
        "key_missing": "No key was found at {path}. Keep the database copy.",
        "key_repaired": "Access to {path} was restricted to your account.",
        "origins": "The configured allowed origins differ from the public URL.",
        "cookies": "The secure-cookie setting disagrees with the public URL.",
        "network": (
            "Inkstage is listening beyond this computer. "
            "Use a reverse proxy with TLS and a password attempt limit."
        ),
        "network_public_url": (
            "Set INKSTAGE_PUBLIC_URL before listening beyond this computer."
        ),
        "network_password": (
            "Start Inkstage on this computer and set a start password in Settings "
            "before listening beyond it."
        ),
        "local_owner_missing": "Inkstage could not find the owner of this database.",
        "hidden_accounts": (
            "This database also contains {count} other accounts. "
            "Inkstage has kept them and does not show their work."
        ),
        "port": "Another program is using port {old}. Use {new} from now on? [y/N] ",
        "port_declined": "Close the program using the port, then start Inkstage again.",
        "bind": "Check INKSTAGE_HOST, INKSTAGE_PORT or launch.toml, then restart.",
        "fixed_port": (
            "Port {port} is in use. Close the other program or change INKSTAGE_PORT "
            "and the public URL in the environment or {path}."
        ),
        "boot": "Inkstage is starting. Keep this window open.",
        "starting": "Inkstage is already starting or stopping. Try again shortly.",
        "running": "Inkstage is already running at {url}.",
        "running_other_version": (
            "Another Inkstage build is open. Close its window first."
        ),
        "build_missing": "Build information is missing. Extract the entire ZIP again.",
        "ready": (
            "Inkstage is open at {url} with data in {data}. "
            "Keep this window open or close it to stop. "
            "Use {backup} to save a copy elsewhere."
        ),
        "browser": "The browser could not open. Start Inkstage again to retry.",
        "startup": "Inkstage could not start. Keep the files in {path} and try again.",
        "sqlite": "Select a file-backed SQLite database for the launcher.",
        "newer": (
            "The database at {path} needs a newer version of Inkstage. "
            "Keep the file and start the newer version."
        ),
        "db_locked": "Another program is using {path}. Close it, then start Inkstage.",
        "db_damaged": "The database at {path} is damaged. Keep it for recovery.",
        "db_access": "Cannot read {path}. Check disk and file access, then retry.",
        "unknown_schema": "Inkstage does not recognize {path}. Check the data folder.",
        "missing_database": "The database at {path} is missing.",
        "missing_location": (
            "If you moved the data folder or its drive is disconnected, put it back "
            "and start Inkstage again."
        ),
        "empty_database": "The database at {path} is empty.",
        "backup_date": "Backup date {date}.",
        "recovery_copy": "In {restore}, select the verified copy at {path}.",
        "safety_available": "{restore} also lists earlier safety folders.",
        "no_recovery_copy": "No verified copy in {path}. Check other backup folders.",
        "choose_empty": (
            "Use {restore} to recover a copy or look in another folder. "
            "To start empty, run {start} and type EMPTY."
        ),
        "empty_prompt": "Type EMPTY and press Enter to start with an empty database. ",
        "empty_word": "empty",
        "empty_cancelled": "Inkstage did not start and left your data as it was.",
        "empty_refused": "Empty start cancelled. Open {restore} to find a copy.",
        "empty_confirmed": "Starting with an empty database as requested.",
        "recover_damaged": "Use {restore} when you have a verified copy.",
        "migration": "The data upgrade failed at {path}. Keep the file and retry.",
        "migration_copy": "The data upgrade failed. Keep the verified copy at {path}.",
        "migration_configuration": "Could not prepare database migrations. {detail}",
        "extension_migration": (
            "The upgrade for extension {name} failed. Keep the database at {path}."
        ),
        "extension_migration_copy": (
            "The upgrade for extension {name} failed. Keep the verified copy at {path}."
        ),
        "extension_newer": (
            "Extension {name} does not recognize the database revision at {path}."
        ),
        "postgres_extension_migration": (
            "Extension {name} has pending migrations. Back up PostgreSQL with pg_dump "
            "and run python -m app.cli migrate before starting."
        ),
        "backup_ok": "A verified database backup was written to {path}.",
        "backup_picker": "Choose a folder for the backup.",
        "backup_cancelled": "Nothing was saved, so open {backup} to try again.",
        "backup_failed": (
            "Could not verify a copy in {path}. "
            "Check free space, folder access and the source."
        ),
        "daily_failed": (
            "Today's backup could not be saved in {path}. Check space and access, "
            "or use {backup} to save a copy elsewhere."
        ),
        "backup_missing": "There is no SQLite database to back up.",
        "backup_postgres": "Use pg_dump to back up the PostgreSQL database.",
        "postgres_migration": (
            "Back up PostgreSQL with pg_dump and run the server migrations "
            "before starting."
        ),
        "backup_key": "This copy includes master keys that can unlock model keys.",
        "prune": "Older copies remain in {path}. Check available disk space.",
        "guard_access": (
            "Cannot use {path}. Close Inkstage and copy the home to a writable disk."
        ),
        "restore_postgres": "Use PostgreSQL's recovery tools for this database.",
        "restore_running": "Close Inkstage before restoring a copy or starting empty.",
        "restore_item": "{number}. {date}, {size} bytes, {projects} projects, {name}",
        "restore_safety_item": "{number}. The state before the restore of {date}",
        "restore_choose": "Enter a copy number or press Enter to cancel. ",
        "restore_choose_or_browse": (
            "Enter a copy number, type F for another folder, or press Enter to cancel. "
        ),
        "restore_folder_prompt": "Paste a folder path or press Enter to cancel. ",
        "restore_moved_copy": "Restore the database from this folder? [y/N] ",
        "restore_found_database": "Found a database at {path}.",
        "restore_cancelled": "Restore cancelled. You can start Inkstage normally.",
        "restore_choice_invalid": "Open {restore} and enter a number from the list.",
        "restore_folder_missing": "The folder {path} was not found.",
        "restore_invalid": "{path} failed verification. Choose another copy.",
        "restore_failed": (
            "Could not prepare a restore in {path}. Check free space and access."
        ),
        "restore_pending": (
            "The restore is paused at {path}. "
            "Close other programs using the data, then retry."
        ),
        "restore_ok": "The replacement is in place. The previous files are in {path}.",
        "restore_password_before": (
            "Restoring a copy also brings back the start password from that day. "
            "If you no longer know the start password, use {reset} after restoring."
        ),
        "restore_password_after": (
            "The start password from the day of the backup is active again. "
            "Use {reset} if you need a new start password."
        ),
        "password": "New start password: ",
        "password_invalid": "Enter a valid password with at least 10 characters.",
        "password_terminal": "Use a terminal that can accept a hidden password.",
        "reset_ok": "The start password was reset.",
        "proxy_prompt": (
            "Enter the HTTP or HTTPS address of your trusted proxy "
            "(for example http://127.0.0.1:7890). Enter a blank line to turn "
            "it off. Your input is hidden: "
        ),
        "proxy_terminal": "Use a terminal that can hide the proxy address.",
        "proxy_socks": (
            "A SOCKS address cannot be used. Enter the HTTP port of your proxy "
            "program; most programs show one, often called the HTTP or mixed port."
        ),
        "proxy_invalid": (
            "This is not a proxy address. It should look like http://127.0.0.1:7890, "
            "without anything after the port."
        ),
        "proxy_saved": "Saved: {address}. Restart Inkstage to apply it.",
        "proxy_off": "The proxy is turned off. Restart Inkstage to apply it.",
        "reset_failed": "The start password could not be reset.",
    },
    "zh": {
        "help": (
            "启动墨台或管理本地数据。\n"
            "  {start} [--no-browser] [--empty]\n"
            "  {backup} --to 目录 [--include-key]\n"
            "  {restore} [--from 副本 | --folder 目录]\n"
            "  {reset}\n"
            "  {proxy}"
        ),
        "arguments": "命令参数无效。请使用 --help 查看用法。",
        "config": "请检查 {path} 和以 INKSTAGE 开头的环境设置，再启动墨台。",
        "config_home": "请检查墨台主目录是否可用，再启动墨台。",
        "data": "无法准备 {path}，请检查磁盘空间和文件夹是否可写。",
        "web": "墨台的网页文件不完整，请重新解压墨台程序。",
        "new_key": "已生成新的主密钥，请保持窗口打开。",
        "setup_record_failed": (
            "无法在 {path} 保存首次设置记录。请保留数据，检查文件夹权限后重启墨台。"
        ),
        "lost_key": (
            "找不到原来的主密钥文件，已生成新密钥。稿件仍在。"
            "请打开「模型密钥」，重新填写以前用过的模型密钥。"
        ),
        "bad_key_file": (
            "墨台无法使用主密钥文件 {path}。如果有可用的备份，请用备份替换这个文件。"
            "如果没有备份，请把这个文件移到别处保管，再启动墨台。墨台会生成新的主密钥。"
            "稿件仍在。启动后，请打开「模型密钥」，重新填写以前用过的模型密钥。"
        ),
        "bad_key_env": "主密钥设置无效，请检查 INKSTAGE_MASTER_KEYS 后重试。",
        "key_missing": "找不到主密钥文件 {path}，请保留数据库副本。",
        "key_repaired": "已修正 {path} 的权限，现在只有你的系统账号可以访问它。",
        "origins": "允许来源与公开网址不一致，请检查 INKSTAGE_ALLOWED_ORIGINS。",
        "cookies": "会话设置与公开网址不一致，请检查 INKSTAGE_COOKIE_SECURE。",
        "network": "墨台已允许其他电脑访问。请在代理配置 TLS 和密码限流。",
        "network_public_url": "在监听本机以外的连接前，请先设置 INKSTAGE_PUBLIC_URL。",
        "network_password": "请先在本机的设置中设好启动密码，再允许其他电脑访问。",
        "local_owner_missing": "找不到这份数据库的主人。",
        "hidden_accounts": (
            "这份数据里还有 {count} 个其他账号，墨台没有显示它们的作品，也没有删除。"
        ),
        "port": "端口 {old} 已被占用，若同意以后改用 {new}，请输入 y 并按回车。 ",
        "port_declined": "请关闭占用端口的程序，再启动墨台。",
        "bind": "请检查 launch.toml 或 INKSTAGE_HOST 和 INKSTAGE_PORT 后重试。",
        "fixed_port": (
            "端口 {port} 已被占用，请关闭其他程序，"
            "或修改环境设置或 {path} 中的端口和网址。"
        ),
        "boot": "正在启动墨台，请保持窗口打开。",
        "starting": "墨台正在启动或退出。请稍后重试。",
        "running": "墨台已在 {url} 运行。",
        "running_other_version": "另一个版本的墨台还开着，请先关闭它的窗口。",
        "build_missing": "找不到版本信息，请重新解压整个压缩包。",
        "ready": (
            "墨台已启动，网址是 {url}。你的数据保存在 {data}。"
            "使用时请保持这个窗口打开，关闭窗口即可退出。"
            "要把副本存到别处，请打开「{backup}」。"
        ),
        "browser": "无法打开浏览器。请再次启动墨台以重试。",
        "startup": "墨台无法启动，请保留 {path} 中的文件并重试。",
        "sqlite": "请为启动器选择基于文件的 SQLite 数据库。",
        "newer": "{path} 需要较新版本的墨台，请保留文件并用较新版本打开。",
        "db_locked": "其他程序正在使用 {path}，请关闭该程序后重试。",
        "db_damaged": "{path} 已损坏，请保留原文件以便恢复。",
        "db_access": "无法读取 {path}，请检查磁盘或文件是否可访问。",
        "unknown_schema": "墨台无法识别 {path}，请确认数据文件夹是否正确。",
        "missing_database": "找不到数据库 {path}。",
        "missing_location": (
            "请检查数据文件夹是否移动过，或磁盘是否已连接，再重启墨台。"
        ),
        "empty_database": "数据库 {path} 是空的。",
        "backup_date": "找到备份，日期为 {date}。",
        "recovery_copy": "请使用「{restore}」选择最近校验通过的副本 {path}。",
        "safety_available": "「{restore}」也会列出历次恢复前保存的数据。",
        "no_recovery_copy": "在 {path} 找不到校验通过的副本，请检查其他备份位置。",
        "choose_empty": (
            "请运行「{restore}」还原副本或到其他文件夹查找。"
            "如果要从空白开始，请运行「{start}」，然后输入「空白」。"
        ),
        "empty_prompt": "如要从空白开始，请输入「空白」并按回车。 ",
        "empty_word": "空白",
        "empty_cancelled": "墨台未启动，原有数据保持不变。",
        "empty_refused": "已取消从空白开始。可以打开「{restore}」查看可用的副本。",
        "empty_confirmed": "墨台将从空白开始。启动后，请在浏览器中完成设置。",
        "recover_damaged": "如有校验通过的副本，请打开「{restore}」。",
        "migration": "升级 {path} 时出错，请保留文件并重试。",
        "migration_copy": "升级数据时出错，请保留校验通过的副本 {path}。",
        "migration_configuration": "无法准备数据库迁移。{detail}",
        "extension_migration": "扩展 {name} 升级失败，请保留位于 {path} 的数据库。",
        "extension_migration_copy": (
            "扩展 {name} 升级失败，请保留校验通过的副本 {path}。"
        ),
        "extension_newer": "扩展 {name} 无法识别 {path} 中的数据库版本。",
        "postgres_extension_migration": (
            "扩展 {name} 有待运行的迁移。请先用 pg_dump 备份 PostgreSQL，"
            "然后运行 python -m app.cli migrate，再启动墨台。"
        ),
        "backup_ok": "备份已保存至 {path}，并已验证可以读取。",
        "backup_picker": "选择保存备份的文件夹",
        "backup_cancelled": "没有保存备份，要重试请重新打开「{backup}」。",
        "backup_failed": (
            "无法在 {path} 保存校验通过的副本，请检查空间、文件夹和源文件。"
        ),
        "daily_failed": (
            "无法在 {path} 保存今日备份，请检查空间或选用「{backup}」另存。"
        ),
        "backup_missing": "找不到可备份的数据库，请检查数据文件夹。",
        "backup_postgres": "请使用 pg_dump 备份 PostgreSQL 数据库。",
        "postgres_migration": (
            "请先用 pg_dump 备份 PostgreSQL 并运行服务端迁移，再启动墨台。"
        ),
        "backup_key": "此备份附带可解开模型密钥的文件，请将它单独妥善保存。",
        "prune": "旧备份仍保存在 {path}，请检查磁盘剩余空间。",
        "guard_access": "无法使用 {path}，请关闭墨台，并将主目录复制到可写的磁盘。",
        "restore_postgres": "此数据库使用 PostgreSQL，请用其恢复工具还原数据。",
        "restore_running": "请关闭墨台，再恢复副本或选择从空白开始。",
        "restore_item": "{number}. {date}，{size} 字节，{projects} 个项目，{name}",
        "restore_safety_item": "{number}. 恢复前的数据，恢复时间为 {date}",
        "restore_choose": "输入副本编号，或直接按回车取消。 ",
        "restore_choose_or_browse": (
            "输入副本编号，输入 F 到其他文件夹查找，或按回车取消。 "
        ),
        "restore_folder_prompt": "粘贴备份文件夹的地址，或直接按回车取消。 ",
        "restore_moved_copy": "恢复这个文件夹里的数据库？输入 y 确认，或按回车取消。 ",
        "restore_found_database": "在 {path} 找到了数据库。",
        "restore_cancelled": "已取消恢复，可照常启动墨台。",
        "restore_choice_invalid": "请重新打开「{restore}」并输入列表中的编号。",
        "restore_folder_missing": "找不到文件夹 {path}。",
        "restore_invalid": "副本 {path} 校验未通过，请选择其他副本。",
        "restore_failed": "无法在 {path} 准备恢复，请检查空间及文件夹是否可写。",
        "restore_pending": "恢复尚未完成，文件在 {path}。请关闭占用数据的程序后重试。",
        "restore_ok": "恢复完成，可以启动墨台。恢复前的文件保存在 {path}。",
        "restore_password_before": (
            "启动密码也会回到备份时的密码。如果忘记了当时的启动密码，"
            "恢复后可以运行「{reset}」。"
        ),
        "restore_password_after": (
            "现在使用备份时的密码。如需重设启动密码，请运行「{reset}」。"
        ),
        "password": "新的启动密码：",
        "password_invalid": "请输入至少 10 个字符的有效密码。",
        "password_terminal": "请使用能够隐藏密码输入的终端。",
        "reset_ok": "启动密码已重置。",
        "proxy_prompt": (
            "请输入可信代理的 HTTP 或 HTTPS 地址（例如 http://127.0.0.1:7890）。"
            "直接按回车可关闭代理。输入内容不会显示："
        ),
        "proxy_terminal": "请使用能够隐藏代理地址输入的终端。",
        "proxy_socks": (
            "不能使用 SOCKS 地址。请填写代理程序的 HTTP 端口，"
            "多数代理程序会显示这个端口，常称为“HTTP 端口”或“混合端口”。"
        ),
        "proxy_invalid": "这不是有效的代理地址。应类似 http://127.0.0.1:7890，端口后面不要再有内容。",
        "proxy_saved": "已保存：{address}。重启墨台后生效。",
        "proxy_off": "已关闭代理。重启墨台后生效。",
        "reset_failed": "无法重置启动密码，请确认数据文件夹正确后重试。",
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
    arguments = {**asdict(_ENTRY_NAMES.get() or _SOURCE_ENTRIES), **values}
    text = MESSAGES[_language()][key].format(**arguments)
    encoding = sys.stdout.encoding or "utf-8"
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        text = MESSAGES["en"][key].format(**arguments)
        text = text.encode(encoding, errors="backslashreplace").decode(encoding)
    return text


def say(key: str, **values: object) -> None:
    print(message(key, **values), flush=True)


class LaunchError(Exception):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key = key
        self.values = values
