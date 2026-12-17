from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from .auth import Owner
from .schemas import Body, Brand, Label, PresetView, Settings
from .storage import Database, Favorite, Preset, owned

router = APIRouter()


def template(code, name, counts, ratio="1:1"):
    config = Settings(
        counts=counts,
        quality="2K",
        ratio=ratio,
        layouts={},
        aplus={"mode": "new", "types": [], "modules": [], "counts": {}},
    )
    return {"id": code, "name": name, "official": True, "config": config.model_dump()}


OFFICIAL = [
    template("essentials", "电商基础套图", {"white": 1, "scene": 2, "detail": 1}),
    template(
        "catalog",
        "商品全方位展示",
        {"white": 1, "scene": 1, "feature": 1, "comparison": 1, "size": 1, "detail": 1},
    ),
    template("social", "社交平台图集", {"scene": 2, "feature": 1, "detail": 2}, "4:5"),
]


class PresetDraft(Body):
    name: Label
    config: Brand | Settings


class Toggle(Body):
    favorite: bool


def favorites(db, owner):
    return set(db.scalars(select(Favorite.preset_id).where(Favorite.owner == owner)))


def present(row, marked):
    return {
        "id": row.id,
        "name": row.name,
        "config": row.config,
        "official": False,
        "favorite": row.id in marked,
    }


def user_preset(db, owner, library, preset_id):
    row = owned(db, Preset, owner, preset_id)
    if row.library != library:
        raise HTTPException(404, "记录不存在")
    return row


def library_routes(library: str, config_type: type[Brand | Settings]):
    routes = APIRouter(prefix="/" + library)

    @routes.get("", response_model=list[PresetView])
    def list_presets(owner: Owner, db: Database):
        marked = favorites(db, owner)
        items = []
        if library == "templates":
            items = [{**x, "favorite": x["id"] in marked} for x in OFFICIAL]
        rows = db.scalars(
            select(Preset).filter_by(owner=owner, library=library).order_by(Preset.created_at.desc())
        )
        return items + [present(row, marked) for row in rows]

    def persist(row, body, db):
        if not isinstance(body.config, config_type):
            raise HTTPException(422, "配置与所选类型不匹配")
        row.name = body.name.strip()
        row.config = body.config.model_dump()
        db.add(row)
        db.commit()
        return present(row, favorites(db, row.owner))

    @routes.post("", response_model=PresetView)
    def add(body: PresetDraft, owner: Owner, db: Database):
        return persist(Preset(owner=owner, library=library), body, db)

    @routes.put("/{preset_id}", response_model=PresetView)
    def edit(preset_id: str, body: PresetDraft, owner: Owner, db: Database):
        return persist(user_preset(db, owner, library, preset_id), body, db)

    @routes.delete("/{preset_id}")
    def remove(preset_id: str, owner: Owner, db: Database):
        db.delete(user_preset(db, owner, library, preset_id))
        db.execute(delete(Favorite).filter_by(owner=owner, preset_id=preset_id))
        db.commit()
        return {"deleted": True}

    return routes


router.include_router(library_routes("styles", Brand))
router.include_router(library_routes("templates", Settings))


@router.patch("/templates/{preset_id}/favorite", response_model=PresetView)
def mark(preset_id: str, body: Toggle, owner: Owner, db: Database):
    template = next((item for item in OFFICIAL if item["id"] == preset_id), None)
    if template is None:
        template = present(user_preset(db, owner, "templates", preset_id), set())
    if body.favorite:
        db.add(Favorite(owner=owner, preset_id=preset_id))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            if db.get(Favorite, (owner, preset_id)) is None:
                raise
    else:
        db.execute(delete(Favorite).filter_by(owner=owner, preset_id=preset_id))
        db.commit()
    return {**template, "favorite": body.favorite}
