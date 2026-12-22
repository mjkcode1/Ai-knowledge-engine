from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx

from connectors.base import BaseConnector, ConnectorDocument
from connectors.errors import (
    CredentialExpiredError,
    InsufficientPermissionsError,
    RateLimitError,
)

DOC_PRIORITY = [
    "readme.md",
    "claude.md",
    "contributing.md",
    "architecture.md",
    "docs/",
    "documentation/",
]
CODE_EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java"}
SKIP_PATTERNS = ["/test", "/vendor", "/node_modules"]
MAX_FILE_SIZE = 50000
API_ACCEPT = "application/vnd.github.v3+json"
RAW_ACCEPT = "application/vnd.github.v3.raw"


def _parse_iso8601(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _raise_for_github_error(resp: httpx.Response) -> None:
    if resp.status_code == 401:
        raise CredentialExpiredError("GitHub token is invalid or expired", "github")
    if resp.status_code == 403:
        if "rate limit" in resp.text.lower():
            retry = 60
            if "Retry-After" in resp.headers:
                try:
                    retry = int(resp.headers["Retry-After"])
                except ValueError:
                    pass
            raise RateLimitError("GitHub rate limit hit", retry, "github")
        raise InsufficientPermissionsError("GitHub token lacks required permissions", "github")


def _prioritize_files(all_paths: List[str], max_files: int) -> List[str]:
    priority: List[str] = []
    secondary: List[str] = []

    for path in all_paths:
        lower = path.lower()
        if any(p in lower for p in DOC_PRIORITY):
            priority.append(path)
        elif any(path.endswith(ext) for ext in CODE_EXTENSIONS):
            if not any(p in lower for p in SKIP_PATTERNS):
                secondary.append(path)

    result = priority[:max_files]
    result.extend(secondary[: max_files - len(result)])
    return result


class GitHubConnector(BaseConnector):
    source_type = "github"

    def _headers(self, token: Optional[str], raw: bool = False) -> Dict[str, str]:
        h = {"Accept": RAW_ACCEPT if raw else API_ACCEPT}
        if token:
            h["Authorization"] = f"token {token}"
        return h

    async def validate_credentials(self, config: Dict[str, Any]) -> None:
        token = config.get("token")
        if not token:
            return

        async with httpx.AsyncClient(timeout=10.0, headers=self._headers(token)) as client:
            resp = await client.get("https://api.github.com/user")
            _raise_for_github_error(resp)
            if resp.status_code != 200:
                raise CredentialExpiredError("GitHub token validation failed", "github")

    async def fetch_all(self, config: Dict[str, Any]) -> AsyncGenerator[ConnectorDocument, None]:
        repo = config.get("repo", "")
        if not repo:
            return

        token = config.get("token")
        max_files = config.get("max_files", 50)

        headers = self._headers(token)
        async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
            tree = await self._get_repo_tree(client, repo)
            if tree:
                for path in _prioritize_files(tree, max_files):
                    doc = await self._fetch_file_doc(client, repo, path, token)
                    if doc:
                        yield doc

            async for doc in self._fetch_merged_prs(client, repo, token, max_prs=50):
                yield doc

    async def fetch_since(
        self,
        config: Dict[str, Any],
        last_synced: Optional[datetime],
        cursor: Dict[str, Any],
    ) -> tuple[AsyncGenerator[ConnectorDocument, None], Dict[str, Any]]:
        repo = config.get("repo", "")
        if not repo:
            async def empty():
                if False:
                    yield
            return empty(), cursor

        token = config.get("token")
        headers = self._headers(token)
        new_cursor: Dict[str, Any] = dict(cursor)

        async def gen():
            async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
                async for doc in self._fetch_merged_prs(
                    client, repo, token, last_synced=last_synced, max_prs=50
                ):
                    yield doc

        return gen(), new_cursor

    async def _get_repo_tree(self, client: httpx.AsyncClient, repo: str) -> List[str]:
        resp = await client.get(
            f"https://api.github.com/repos/{repo}/git/trees/main",
            params={"recursive": "1"},
        )
        if resp.status_code == 404:
            resp = await client.get(
                f"https://api.github.com/repos/{repo}/git/trees/master",
                params={"recursive": "1"},
            )
        _raise_for_github_error(resp)
        if resp.status_code != 200:
            return []

        data = resp.json()
        return [item["path"] for item in data.get("tree", []) if item.get("type") == "blob"]

    async def _fetch_file_doc(
        self,
        client: httpx.AsyncClient,
        repo: str,
        path: str,
        token: Optional[str],
    ) -> Optional[ConnectorDocument]:
        file_headers = {"Accept": RAW_ACCEPT}
        if token:
            file_headers["Authorization"] = f"token {token}"

        resp = await client.get(
            f"https://api.github.com/repos/{repo}/contents/{path}",
            headers=file_headers,
        )
        _raise_for_github_error(resp)
        if resp.status_code != 200:
            return None

        content = resp.text
        if len(content) < 30:
            return None

        if len(content) > MAX_FILE_SIZE:
            content = content[:MAX_FILE_SIZE]

        return ConnectorDocument(
            content=content,
            title=path,
            source_type=self.source_type,
            source_url=f"https://github.com/{repo}/blob/main/{path}",
            source_id=f"github:{repo}:{path}",
        )

    async def _fetch_merged_prs(
        self,
        client: httpx.AsyncClient,
        repo: str,
        token: Optional[str],
        last_synced: Optional[datetime] = None,
        max_prs: int = 50,
    ) -> AsyncGenerator[ConnectorDocument, None]:
        page = 1
        per_page = min(30, max_prs)

        while True:
            resp = await client.get(
                f"https://api.github.com/repos/{repo}/pulls",
                params={
                    "state": "closed",
                    "sort": "updated",
                    "direction": "desc",
                    "per_page": per_page,
                    "page": page,
                },
            )
            _raise_for_github_error(resp)
            if resp.status_code != 200:
                raise StopAsyncIteration

            prs = resp.json()
            if not prs:
                break

            for pr in prs:
                merged_at = pr.get("merged_at")
                if not merged_at:
                    continue

                merged_dt = _parse_iso8601(merged_at)
                if last_synced and merged_dt and merged_dt <= last_synced:
                    continue

                title = pr.get("title", "")
                body = pr.get("body", "") or ""
                author = pr.get("user", {}).get("login", "")
                html_url = pr.get("html_url", "")
                number = pr.get("number", 0)
                head_ref = pr.get("head", {}).get("ref", "")
                base_ref = pr.get("base", {}).get("ref", "")

                content = (
                    f"PR #{number}: {title}\n"
                    f"Author: {author} | Merged: {merged_at}\n"
                    f"Branch: {head_ref} → {base_ref}\n\n"
                    f"{body[:2000]}"
                )

                yield ConnectorDocument(
                    content=content,
                    title=f"PR #{number}: {title}",
                    source_type=self.source_type,
                    source_url=html_url,
                    source_id=f"github:{repo}:pr:{number}",
                    author=author,
                    updated_at=merged_dt,
                )

            if len(prs) < per_page:
                break
            page += 1
            if per_page * page > max_prs:
                break
