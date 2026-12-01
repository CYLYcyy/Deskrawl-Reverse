# -*- coding: utf-8 -*-
"""selftest 的临时落盘根：统一到可写的系统临时目录，进程退出时整树删除。

为什么不用裸 `tempfile.mkdtemp`：`tempfile.gettempdir()` 在系统临时目录**不可写**时
（受限沙箱 / 只读 CI）会静默回落到 `os.getcwd()`——而 `--selftest` 的工作目录是
`tools/`，于是 `deskrawl_state_*`、`deskrawl_export_*` 这些子目录直接落进仓库，
`git add tools/` 就会把它们带进提交（实测发生过一次）。这里做两件事：

1. **挑根**：按 `DESKRAWL_SELFTEST_TMP` → TEMP/TMP/TMPDIR → `%LOCALAPPDATA%\\Temp` →
   `~/.cache` 的顺序**真建目录并写标记文件**试（`os.access` 在沙箱里会撒谎，探测完再删又会被拦）；
   全都不行时退回仓库内 `.scratch/selftest-tmp`——宁可写在仓库里，也不能写进 cwd 的源码目录。
2. **清理**：`atexit` 注册整树删除，断言中途抛错也会删干净；`DESKRAWL_SELFTEST_KEEP=1`
   可保留（排查落盘内容时用）。

子目录仍按测试主题命名（`state_*` / `export_*` / `builds_*` / `fp_*` / `log_*`），
失败时便于人工分辨是哪个测试留下的。
"""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile
import uuid

_ROOT = None
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _try_root(base: str) -> str | None:
    """在候选根下开本次运行的目录并写一个标记文件。

    不写「探测文件再删掉」那种探针：受限环境（沙箱/只读 CI）里删除本身会被拦，
    探针反而成了失败点。这里直接建最终目录，写不进去就换下一个候选。
    """
    d = os.path.join(base, f'deskrawl_selftest_{uuid.uuid4().hex[:8]}')
    try:
        os.makedirs(d)
        with open(os.path.join(d, '.ok'), 'wb') as fh:
            fh.write(b'x')
    except OSError:
        return None
    return d


def _candidates():
    explicit = os.environ.get('DESKRAWL_SELFTEST_TMP')
    if explicit:                          # 显式覆盖（受限环境/CI 里指定可用目录）
        yield explicit
    for env in ('TEMP', 'TMP', 'TMPDIR'):
        p = os.environ.get(env)
        if p and os.path.isabs(p):
            yield p
    local = os.environ.get('LOCALAPPDATA')
    if local:
        yield os.path.join(local, 'Temp')
    yield os.path.join(os.path.expanduser('~'), '.cache')
    yield os.path.join(_REPO, '.scratch', 'selftest-tmp')


def root() -> str:
    global _ROOT
    if _ROOT:
        return _ROOT
    for cand in _candidates():
        got = _try_root(cand)
        if got:
            _ROOT = got
            return got
    _ROOT = tempfile.mkdtemp(prefix='deskrawl_fallback_')
    return _ROOT


def tmpdir(prefix: str = 'tmp_') -> str:
    """在本次运行的根目录下开一个子目录（测试按主题传前缀）。"""
    return tempfile.mkdtemp(prefix=prefix, dir=root())


def path(name: str) -> str:
    """根目录下的一个文件路径（调用方自己写）。"""
    return os.path.join(root(), name)


def cleanup() -> None:
    """删除整棵树；幂等，异常吞掉——清理失败不该把一个已通过的测试判红。"""
    global _ROOT
    root, _ROOT = _ROOT, None
    if not root:
        return
    if os.environ.get('DESKRAWL_SELFTEST_KEEP'):
        print(f'[selftest_tmp] 保留临时目录：{root}')
        return
    try:
        shutil.rmtree(root, ignore_errors=True)
    except BaseException:                 # 含 SystemExit：受限环境里的删除钩子会在这层抛，
        pass                              # 清理失败只该留垃圾目录，不该把整个自检判红/改退出码


atexit.register(cleanup)
