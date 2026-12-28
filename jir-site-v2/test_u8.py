"""U8：收尾——交付物完整性静态检查。

检查对象是"仓库门面"本身：README 复现所需信息齐不齐、脱敏干不干净、
拦截层在不在位。U8 不改生产代码，全部测试为静态断言。
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
import re


def test_readme_has_reproduction_info():
    """验收口径'按文档能复现'的最低要求：README 必须交代怎么起、用什么账号、怎么测。"""
    text = (HERE / "README.md").read_text(encoding="utf-8")
    for section in ("快速开始", "演示账号", "测试", "评测", "docker compose up -d",
                    "pytest -q", "DEEPSEEK_API_KEY"):
        assert section in text, f"README 缺关键信息: {section}"


def test_docs_deliverables_exist():
    """仓库门面三件：方案一页纸 + 两份技术设计文档。"""
    assert (HERE / "docs" / "方案一页纸.md").exists()
    assert (HERE / "表结构设计.md").exists()
    assert (HERE / "完整数据流程图.md").exists()


def test_learning_materials_blocked_from_repo():
    """学习过程材料（照敲/任务单/讲稿/手绘图等）只在本地留底，不进仓库；
    .gitignore 必须守住，防止以后误传把作品集门面弄花。"""
    gi = (HERE / ".gitignore").read_text(encoding="utf-8")
    for pat in ("U*任务单.md", "讲稿.md", "照敲/", "docs/手绘图/", "来源核对记录.md"):
        assert pat in gi, f".gitignore 缺学习材料排除: {pat}"


def test_no_real_key_in_repo_files():
    """全仓库文本文件扫真实形态的 key（sk- 后跟 20 位以上字母数字）。

    手绘图里的 sk-... 是示意占位，不匹配长 key 模式，不误伤。
    """
    pat = re.compile(r"sk-[A-Za-z0-9]{20,}")
    hits = []
    for p in HERE.rglob("*"):
        if not p.is_file() or p.suffix.lower() in (".db", ".npz", ".png", ".jpg", ".exe"):
            continue
        if p.name == ".env":
            continue  # .env 是 key 的合法本机存放处（git/docker 双拦截），只扫其余文件
        if any(part in (".git", "__pycache__", ".pytest_cache", ".idea") for part in p.parts):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, PermissionError):
            continue
        if pat.search(text):
            hits.append(str(p.relative_to(HERE)))
    assert hits == [], f"疑似真实 key 残留: {hits}"


def test_env_blocked_both_layers():
    """.env 三层拦截：git 不进仓库、docker 不进镜像、example 有指引。"""
    assert ".env" in (HERE / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in (HERE / ".dockerignore").read_text(encoding="utf-8")
    assert "DEEPSEEK_API_KEY" in (HERE / ".env.example").read_text(encoding="utf-8")


def test_demo_accounts_are_fake_data():
    """演示口令只允许出现在种子脚本/README（模拟数据声明语境），不允许出现在服务端逻辑。"""
    assert "Wl@2026" in (HERE / "seed_data.py").read_text(encoding="utf-8")
    for code_file in ("api.py", "auth.py", "jir_db.py"):
        assert "Wl@2026" not in (HERE / code_file).read_text(encoding="utf-8"), \
            f"{code_file} 不允许硬编码演示口令"


def test_dockerfile_builds_seed_from_source():
    """仓库不带二进制库文件（根仓库 *.db/*.npz 被排除），Dockerfile 必须在构建期现做种子，
    否则新鲜克隆 docker build 会在 COPY 缺源处直接失败（U8 验收挖出的复现断点）。"""
    text = (HERE / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY jir_v2.db" not in text, "不允许 COPY 二进制库文件进镜像（仓库里没有）"
    assert "import_seed.py --stage full" in text
    assert "build_vectors" in text
