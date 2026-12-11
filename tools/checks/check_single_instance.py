"""单实例锁。

不测弹窗（那需要 QApplication + 阻塞 exec），只测锁本身的语义：
第一个实例拿到、第二个拿不到、释放后又能拿到。
"""

from _harness import bootstrap, check, equal, run


def main() -> None:
    app, win = bootstrap()

    from qtui.single_instance import SingleInstance

    first = SingleInstance()
    check("第一个实例拿到锁", first.try_acquire())

    second = SingleInstance()
    check("第二个实例拿不到锁", not second.try_acquire())

    first.release()
    third = SingleInstance()
    check("释放后可以重新拿到", third.try_acquire())
    third.release()


if __name__ == "__main__":
    raise SystemExit(run(main))
