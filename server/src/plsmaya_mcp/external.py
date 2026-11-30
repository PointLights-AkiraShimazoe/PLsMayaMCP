# -*- coding: utf-8 -*-
"""外部アセット/AI生成連携(既定オフ: PLSMCP_ENABLE_EXTERNAL=1 で公開)。

blender-mcp(ahujasid) の PolyHaven / Sketchfab / Hyper3D Rodin 連携を Maya 向けに移植。
ダウンロードは MCP サーバ側(ネットワークを持つ側)で行い、Maya にはローカルパスだけ渡す。
→ Maya プロセスをネットワーク待ちで固めない / Maya 側に通信コードを置かない。

注意:
    - 取得アセットのライセンスは結果の license 欄を必ずユーザーに伝えること(Sketchfab は作品ごとに異なる)
    - 業務データ(社内モデル/画像)を外部 AI 生成 API に送らないこと
    - 本モジュールは API 仕様変更の影響を受けやすい。未実機検証。
"""
import base64
import os
import zipfile
from typing import Any, Literal, Optional

import httpx
from mcp.types import ToolAnnotations

from . import config, safety

UA = {"User-Agent": "PLsMayaMCP/0.1"}
IMPORT_PRIORITY = (".fbx", ".usdz", ".usd", ".usdc", ".abc", ".obj", ".gltf", ".glb")
# PolyHaven テクスチャマップ名 → material_set_texture のスロット(Maya は OpenGL 系 Y+ 法線)
PH_MAPS = {"Diffuse": "base_color", "diff": "base_color", "nor_gl": "normal", "Rough": "roughness",
           "rough": "roughness", "Metal": "metalness", "metal": "metalness"}


def _dl_dir(*parts):
    d = os.path.join(config.DOWNLOAD_DIR, *parts)
    os.makedirs(d, exist_ok=True)
    return d


async def _download(client, url, dest):
    async with client.stream("GET", url, headers=UA, follow_redirects=True, timeout=300) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            async for chunk in r.aiter_bytes(1 << 16):
                f.write(chunk)
    return dest


def _safe_extract(zip_path, dest):
    """Zip Slip 対策つき展開。"""
    root = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path) as z:
        for m in z.infolist():
            target = os.path.realpath(os.path.join(dest, m.filename))
            if not (target == root or target.startswith(root + os.sep)):
                raise RuntimeError("不正なパスを含むzipです: {}".format(m.filename))
        z.extractall(dest)


def _find_importable(folder):
    found = []
    for base, _dirs, files in os.walk(folder):
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext in IMPORT_PRIORITY:
                found.append((IMPORT_PRIORITY.index(ext), os.path.join(base, f)))
    return sorted(found)[0][1] if found else None


def register(mcp, call):
    ext = ToolAnnotations(openWorldHint=True)

    # ------------------------------------------------------------------ Poly Haven (APIキー不要, CC0)
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    async def polyhaven_search(asset_type: Literal["hdris", "textures", "models"] = "models",
                               query: Optional[str] = None, categories: Optional[str] = None,
                               limit: int = 20) -> dict[str, Any]:
        """Poly Haven(CC0)のアセット検索。query は名前/タグの部分一致。"""
        params = {"t": asset_type}
        if categories:
            params["c"] = categories
        async with httpx.AsyncClient() as c:
            r = await c.get("https://api.polyhaven.com/assets", params=params, headers=UA, timeout=30)
            r.raise_for_status()
            data = r.json()
        items = []
        q = (query or "").lower()
        for aid, info in data.items():
            hay = " ".join([aid, info.get("name", "")] + info.get("tags", []) + info.get("categories", [])).lower()
            if q and q not in hay:
                continue
            items.append({"id": aid, "name": info.get("name"), "categories": info.get("categories", [])[:5],
                          "downloads": info.get("download_count", 0)})
        items.sort(key=lambda x: -x["downloads"])
        return {"total": len(items), "items": items[:limit], "license": "CC0"}

    @mcp.tool(annotations=ext)
    async def polyhaven_download(asset_id: str, asset_type: Literal["hdris", "textures", "models"],
                                 resolution: str = "2k", assign_to: Optional[list[str]] = None) -> dict[str, Any]:
        """Poly Haven アセットを取得して Maya に取り込む。
        hdris→HDRIドーム(要mtoa) / textures→standardSurface作成(assign_toで割当) / models→FBX優先で読込。"""
        async with httpx.AsyncClient() as c:
            r = await c.get("https://api.polyhaven.com/files/{}".format(asset_id), headers=UA, timeout=30)
            r.raise_for_status()
            files = r.json()
            folder = _dl_dir("polyhaven", asset_id)

            def pick_res(d):
                return d.get(resolution) or d[sorted(d.keys())[0]]

            if asset_type == "hdris":
                entry = pick_res(files["hdri"])
                fmt = "hdr" if "hdr" in entry else "exr"
                url = entry[fmt]["url"]
                p = await _download(c, url, os.path.join(folder, os.path.basename(url)))
                res = await call("light_create_hdri", {"path": p, "name": "{}_dome".format(asset_id)})
                return {"downloaded": p, "maya": res, "license": "CC0"}

            if asset_type == "textures":
                mat = await call("material_create", {"name": "{}_mtl".format(asset_id)})
                connected = {}
                for map_name, slot in PH_MAPS.items():
                    if map_name not in files or slot in connected:
                        continue
                    entry = pick_res(files[map_name])
                    fmt = "jpg" if "jpg" in entry else ("png" if "png" in entry else sorted(entry)[0])
                    url = entry[fmt]["url"]
                    p = await _download(c, url, os.path.join(folder, os.path.basename(url)))
                    await call("material_set_texture", {"material": mat["shader"], "slot": slot, "path": p})
                    connected[slot] = p
                if assign_to:
                    await call("material_assign", {"material": mat["shader"], "targets": assign_to})
                return {"material": mat, "maps": connected, "license": "CC0"}

            # models
            for fmt in ("fbx", "usd", "gltf"):
                if fmt in files:
                    entry = pick_res(files[fmt])[fmt]
                    break
            else:
                raise RuntimeError("取り込める形式がありません: {}".format(list(files)))
            main = await _download(c, entry["url"], os.path.join(folder, os.path.basename(entry["url"])))
            for rel, inc in (entry.get("include") or {}).items():
                dest = os.path.realpath(os.path.join(folder, rel))
                if not dest.startswith(os.path.realpath(folder)):
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                await _download(c, inc["url"], dest)
        res = await call("scene_import", {"path": main, "group_name": "{}_grp".format(asset_id)}, timeout=600)
        return {"downloaded": main, "maya": res, "license": "CC0"}

    # ------------------------------------------------------------------ Sketchfab (APIキー必要)
    def _sf_headers():
        if not config.SKETCHFAB_API_KEY:
            raise RuntimeError("SKETCHFAB_API_KEY が未設定です")
        return dict(UA, Authorization="Token {}".format(config.SKETCHFAB_API_KEY))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    async def sketchfab_search(query: str, limit: int = 10, downloadable: bool = True) -> dict[str, Any]:
        """Sketchfab モデル検索。ライセンスは作品ごとに異なるので必ず確認する。"""
        async with httpx.AsyncClient() as c:
            r = await c.get("https://api.sketchfab.com/v3/search", headers=_sf_headers(), timeout=30,
                            params={"type": "models", "q": query, "count": limit, "downloadable": downloadable})
            r.raise_for_status()
            res = r.json().get("results", [])
        return {"items": [{
            "uid": m.get("uid"), "name": m.get("name"), "author": (m.get("user") or {}).get("username"),
            "license": (m.get("license") or {}).get("label"), "faces": m.get("faceCount"),
            "url": m.get("viewerUrl")} for m in res]}

    @mcp.tool(annotations=ext)
    async def sketchfab_download(uid: str, name: Optional[str] = None) -> dict[str, Any]:
        """Sketchfab モデルを取得して Maya に読込(USDZ 優先。glTF は Maya 側に対応トランスレータが必要)。"""
        async with httpx.AsyncClient() as c:
            r = await c.get("https://api.sketchfab.com/v3/models/{}/download".format(uid),
                            headers=_sf_headers(), timeout=30)
            r.raise_for_status()
            links = r.json()
            info = (await c.get("https://api.sketchfab.com/v3/models/{}".format(uid),
                                headers=_sf_headers(), timeout=30)).json()
            key = next((k for k in ("usdz", "source", "gltf", "glb") if k in links), None)
            if not key:
                raise RuntimeError("ダウンロード可能な形式がありません: {}".format(list(links)))
            folder = _dl_dir("sketchfab", uid)
            raw = await _download(c, links[key]["url"], os.path.join(folder, "download_{}".format(key)))
        if zipfile.is_zipfile(raw):
            _safe_extract(raw, folder)
            target = _find_importable(folder)
        else:
            target = raw + {"usdz": ".usdz", "glb": ".glb"}.get(key, "")
            os.replace(raw, target)
        if not target:
            raise RuntimeError("読み込み可能なファイルが見つかりません(フォルダ: {})".format(folder))
        res = await call("scene_import", {"path": target, "group_name": name or "sketchfab_{}".format(uid[:8])},
                         timeout=600)
        return {"file": target, "format": key, "maya": res,
                "license": (info.get("license") or {}).get("label"),
                "author": (info.get("user") or {}).get("username")}

    # ------------------------------------------------------------------ Hyper3D Rodin (APIキー必要)
    @mcp.tool(annotations=ext)
    async def rodin_generate(prompt: Optional[str] = None, image_paths: Optional[list[str]] = None,
                             tier: Literal["Sketch", "Regular", "Detail", "Smooth"] = "Regular",
                             geometry_format: Literal["fbx", "glb", "usdz", "obj"] = "fbx") -> dict[str, Any]:
        """テキスト/画像から3Dモデル生成ジョブを投入。戻り値の job を rodin_status / rodin_import に渡す。
        社外秘の画像・デザインを送らないこと。"""
        if not prompt and not image_paths:
            raise RuntimeError("prompt か image_paths のどちらかが必要です")
        for p in image_paths or []:
            safety.check_path(p, must_exist=True)
        async with httpx.AsyncClient(timeout=120) as c:
            if config.RODIN_API_KEY:
                h = {"Authorization": "Bearer {}".format(config.RODIN_API_KEY)}
                files = [("images", (os.path.basename(p), open(p, "rb"))) for p in image_paths or []]
                data = {"tier": tier, "geometry_file_format": geometry_format, "material": "PBR"}
                if prompt:
                    data["prompt"] = prompt
                try:
                    r = await c.post("https://hyperhuman.deemos.com/api/v2/rodin", headers=h, data=data,
                                     files=files or None)
                finally:
                    for _n, (_f, fh) in files:
                        fh.close()
                r.raise_for_status()
                j = r.json()
                return {"job": {"mode": "main", "task_uuid": j.get("uuid"),
                                "subscription_key": (j.get("jobs") or {}).get("subscription_key")}}
            if config.FAL_KEY:
                h = {"Authorization": "Key {}".format(config.FAL_KEY)}
                body = {"tier": tier, "geometry_file_format": geometry_format}
                if prompt:
                    body["prompt"] = prompt
                if image_paths:
                    body["input_image_urls"] = [
                        "data:image/{};base64,{}".format(os.path.splitext(p)[1].lstrip(".") or "png",
                                                         base64.b64encode(open(p, "rb").read()).decode())
                        for p in image_paths]
                r = await c.post("https://queue.fal.run/fal-ai/hyper3d/rodin", headers=h, json=body)
                r.raise_for_status()
                return {"job": {"mode": "fal", "request_id": r.json().get("request_id")}}
        raise RuntimeError("RODIN_API_KEY または FAL_KEY が未設定です")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    async def rodin_status(job: dict[str, Any]) -> dict[str, Any]:
        """生成ジョブの状態。done=true になったら rodin_import。"""
        async with httpx.AsyncClient(timeout=60) as c:
            if job.get("mode") == "main":
                r = await c.post("https://hyperhuman.deemos.com/api/v2/status",
                                 headers={"Authorization": "Bearer {}".format(config.RODIN_API_KEY)},
                                 json={"subscription_key": job["subscription_key"]})
                r.raise_for_status()
                st = [x.get("status") for x in r.json().get("jobs", [])]
                return {"statuses": st, "done": bool(st) and all(s == "Done" for s in st),
                        "failed": any(s == "Failed" for s in st)}
            r = await c.get("https://queue.fal.run/fal-ai/hyper3d/requests/{}/status".format(job["request_id"]),
                            headers={"Authorization": "Key {}".format(config.FAL_KEY)})
            r.raise_for_status()
            s = r.json().get("status")
            return {"status": s, "done": s == "COMPLETED"}

    @mcp.tool(annotations=ext)
    async def rodin_import(job: dict[str, Any], name: str = "rodin_model") -> dict[str, Any]:
        """完了した生成結果をダウンロードして Maya に読込。読込後 mesh_info で検品すること。"""
        folder = _dl_dir("rodin", name)
        async with httpx.AsyncClient(timeout=300) as c:
            if job.get("mode") == "main":
                r = await c.post("https://hyperhuman.deemos.com/api/v2/download",
                                 headers={"Authorization": "Bearer {}".format(config.RODIN_API_KEY)},
                                 json={"task_uuid": job["task_uuid"]})
                r.raise_for_status()
                items = r.json().get("list", [])
                items.sort(key=lambda x: IMPORT_PRIORITY.index(os.path.splitext(x["name"])[1].lower())
                           if os.path.splitext(x["name"])[1].lower() in IMPORT_PRIORITY else 99)
                if not items:
                    raise RuntimeError("ダウンロード対象がありません")
                paths = []
                for it in items:
                    dest = os.path.join(folder, os.path.basename(it["name"]))
                    paths.append(await _download(c, it["url"], dest))
            else:
                r = await c.get("https://queue.fal.run/fal-ai/hyper3d/requests/{}".format(job["request_id"]),
                                headers={"Authorization": "Key {}".format(config.FAL_KEY)})
                r.raise_for_status()
                url = r.json()["model_mesh"]["url"]
                paths = [await _download(c, url, os.path.join(folder, os.path.basename(url.split("?")[0])))]
        target = _find_importable(folder) or paths[0]
        if zipfile.is_zipfile(target):
            _safe_extract(target, folder)
            target = _find_importable(folder)
        res = await call("scene_import", {"path": target, "group_name": name}, timeout=600)
        return {"file": target, "maya": res,
                "next": "mesh_info で non-manifold 等を検品し、必要なら mesh_cleanup / mesh_reduce"}


