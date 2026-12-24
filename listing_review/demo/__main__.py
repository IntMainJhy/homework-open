"""启动本地审核演示服务。"""

import argparse
from pathlib import Path

from listing_review.demo.server import DEFAULT_AUDIT, DEFAULT_RULES, DemoRunner, DemoServer


def main() -> None:
    parser = argparse.ArgumentParser(description="商品上架资料审核演示")
    parser.add_argument("--port", type=int, default=8765, help="本地 HTTP 端口")
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES, help="规则版本文件")
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT, help="本地演示审计日志")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口须为 1 到 65535 的整数")

    runner = DemoRunner(args.audit, args.rules)
    address = ("127.0.0.1", args.port)
    try:
        with DemoServer(address, runner) as server:
            print(f"商品上架资料审核演示已启动：http://127.0.0.1:{args.port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        print("\n演示服务已停止。")
    except OSError as error:
        parser.exit(2, f"无法启动演示服务：{error}\n")


if __name__ == "__main__":
    main()
