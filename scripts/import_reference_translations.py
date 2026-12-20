"""Import MIT-licensed translation data without executing the reference application."""
import json
from pathlib import Path
import pprint
import re

root = Path(__file__).resolve().parents[1]
source = (root / "Opensky/app/i18n.js").read_text(encoding="utf-8")
translations = {}
for name, locale in (("korean", "ko"), ("simplifiedChinese", "zh-Hans"), ("traditionalChinese", "zh-Hant")):
    body = source.split("const " + name + " = {", 1)[1].split("\n};", 1)[0]
    pairs = re.findall(r'("(?:[^"\\]|\\.)*")\s*:\s*("(?:[^"\\]|\\.)*")', body)
    translations[locale] = {
        json.loads(key).replace("Opensky", "Notch"): json.loads(value).replace("Opensky", "Notch")
        for key, value in pairs
    }
extra = {
    "Chat": ("채팅", "聊天", "聊天"), "Workflows": ("워크플로", "工作流", "工作流程"),
    "Settings": ("설정", "设置", "設定"), "Setup": ("설정 안내", "初始设置", "初始設定"),
    "Continue": ("계속", "继续", "繼續"), "Back": ("뒤로", "返回", "返回"),
    "Cancel": ("취소", "取消", "取消"), "Allow": ("허용", "允许", "允許"),
    "Stop": ("중지", "停止", "停止"), "Mic": ("마이크", "麦克风", "麥克風"),
    "Save workflow": ("워크플로 저장", "保存工作流", "儲存工作流程"),
    "Clear": ("지우기", "清除", "清除"), "Test connection": ("연결 테스트", "测试连接", "測試連線"),
    "Save key": ("키 저장", "保存密钥", "儲存金鑰"),
    "Sign in with ChatGPT": ("ChatGPT로 로그인", "登录 ChatGPT", "登入 ChatGPT"),
    "Download voice control": ("음성 제어 다운로드", "下载语音控制", "下載語音控制"),
    "Download ChatGPT connector": ("ChatGPT 커넥터 다운로드", "下载 ChatGPT 连接器", "下載 ChatGPT 連接器"),
    "Test microphone": ("마이크 테스트", "测试麦克风", "測試麥克風"),
    "Start setup": ("설정 시작", "开始设置", "開始設定"),
    "Open Chat": ("채팅 열기", "打开聊天", "開啟聊天"),
    "Clear chat history": ("채팅 기록 지우기", "清除聊天记录", "清除聊天記錄"),
    "Run setup again": ("설정 다시 실행", "重新运行设置", "重新執行設定"),
    "Check for updates": ("업데이트 확인", "检查更新", "檢查更新"),
    "Custom instructions": ("사용자 지침", "自定义指令", "自訂指示"),
    "Interface language": ("화면 언어", "界面语言", "介面語言"),
    "Speech language": ("음성 언어", "语音语言", "語音語言"),
}
for key, values in extra.items():
    for locale, value in zip(("ko", "zh-Hans", "zh-Hant"), values):
        translations[locale][key] = value
(root / "src/ui/locale_data.py").write_text(
    '"""MIT-licensed reference translations plus Notch interface labels. See assets/Opensky-LICENSE.txt."""\n\n'
    + "TRANSLATIONS = " + pprint.pformat(translations, width=110, sort_dicts=True) + "\n", encoding="utf-8")
phrases = json.loads((root / "Opensky/app/phrases.json").read_text(encoding="utf-8"))
commands = {}
for entry in phrases.values():
    for kind in ("up", "down", "calculator", "browser"):
        values = entry.get(kind, [])
        for phrase in [values] if isinstance(values, str) else values:
            commands[phrase.casefold()] = kind
(root / "src/core/local_phrases.py").write_text(
    '"""MIT-licensed spoken command phrases. See assets/Opensky-LICENSE.txt."""\n\nQUICK_COMMANDS = '
    + pprint.pformat(commands, width=110, sort_dicts=True) + "\n", encoding="utf-8")
(root / "assets/Opensky-LICENSE.txt").write_text((root / "Opensky/LICENSE").read_text(encoding="utf-8"), encoding="utf-8")
print({locale: len(items) for locale, items in translations.items()}, "phrases", len(commands))
