"""Run the local MCP checks against a temporary, authenticated Readback API."""
import argparse
import asyncio
import socket

import uvicorn

import paired_mcp
from verification_api import app, TOKEN


async def check(providers=False, selected=None):
    # Bind before starting the client so an occupied port never gets our token.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", 8767))
        except OSError:
            print("Cannot bind 127.0.0.1:8767. Stop the existing console first.")
            return False
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            for _ in range(200):
                if task.done():
                    return False
                if server.started:
                    # Discovery uses synchronous HTTP. Keep the server loop free.
                    return await asyncio.to_thread(asyncio.run, paired_mcp.run(TOKEN, providers, interactive=providers, selected=selected))
                await asyncio.sleep(0.05)
            print("Temporary API startup timed out.")
            return False
        finally:
            server.should_exit = True
            await task


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--providers", action="store_true")
    parser.add_argument("--provider", choices=tuple(paired_mcp.DEFAULT_PAIR))
    args = parser.parse_args()
    providers = args.providers or bool(args.provider)
    try:
        passed = asyncio.run(check(providers, args.provider))
    except paired_mcp.DiscoveryError as error:
        print(error)
        return 1
    except ImportError:
        print("Install the MCP Python SDK 1.x in the selected Python environment.")
        return 1
    except Exception as error:
        print("MCP check failed:", type(error).__name__)
        return 1
    if providers and passed is None:
        return 2
    if providers:
        print("Provider checks passed" if passed else "Provider checks did not complete successfully")
    else:
        print("Local MCP checks: 3/3 passed" if passed else "Local MCP checks failed")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
