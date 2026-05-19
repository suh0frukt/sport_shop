from decimal import Decimal
from hashlib import sha256
import base64
import binascii
import hmac
import hashlib
import os
import random
import re
from pathlib import Path
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import Base, apply_schema_patches, engine, get_db
from app.models import (
    AttributeType,
    AttributeValue,
    Brand,
    Cart,
    CartItem,
    Category,
    CategoryUnit,
    Color,
    Country,
    Customer,
    DeliveryAddress,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    ProductAttribute,
    ProductVariant,
    Region,
    Role,
    Settlement,
    Size,
    Street,
    Unit,
    User,
)

UPLOAD_DIR = Path("app/static/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="SportShop")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


@app.on_event("startup")
def startup() -> None:
    Base.metadata.create_all(bind=engine)
    apply_schema_patches(engine)
    with next(get_db()) as db:
        seed_database(db)


def password_hash(password: str) -> str:
    return sha256(password.encode("utf-8")).hexdigest()


def verify_password(password: str, hashed: str) -> bool:
    return password_hash(password) == hashed


CAPTCHA_SECRET = os.environ.get("SPORTSHOP_CAPTCHA_SECRET", "sportshop-captcha-dev-key").encode()


def build_captcha_pair() -> tuple[str, str]:
    a, b = random.randint(1, 9), random.randint(1, 9)
    msg = f"{a}:{b}".encode()
    sig = hmac.new(CAPTCHA_SECRET, msg, hashlib.sha256).hexdigest()
    token = base64.urlsafe_b64encode(f"{a}:{b}:{sig}".encode()).decode()
    return token, f"{a} + {b}"


def verify_captcha_token(token: str | None, answer: str | None) -> bool:
    if not token or answer is None:
        return False
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        a_s, b_s, sig = raw.split(":", 2)
        a, b = int(a_s), int(b_s)
        expected = hmac.new(CAPTCHA_SECRET, f"{a}:{b}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            return False
        return int(str(answer).strip()) == a + b
    except (ValueError, UnicodeDecodeError, binascii.Error):
        return False


def normalize_phone(phone: str) -> str | None:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    if len(digits) == 11 and digits.startswith("7"):
        return "+" + digits
    if 10 <= len(digits) <= 15:
        return "+" + digits
    return None


def is_valid_phone(phone: str) -> bool:
    norm = normalize_phone(phone)
    if norm is None:
        return False
    d = re.sub(r"\D", "", norm)
    if d.startswith("7") and len(d) == 11:
        return True
    return 10 <= len(d) <= 15


def validate_email_format(email: str) -> bool:
    e = (email or "").strip()
    if len(e) < 5 or len(e) > 160 or e.count("@") != 1:
        return False
    local, domain = e.split("@", 1)
    if not local or not domain or "." not in domain:
        return False
    if local.startswith(".") or ".." in local or domain.startswith("."):
        return False
    if re.match(r"^[a-zA-Z0-9_.+-]+$", local) is None:
        return False
    if re.match(r"^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", domain) is None:
        return False
    return True


def request_wants_json(request: Request) -> bool:
    return "application/json" in (request.headers.get("accept") or "")


def safe_internal_path(next_raw: str | None, default: str) -> str:
    if not next_raw:
        return default
    n = next_raw.strip()
    if not n.startswith("/") or n.startswith("//"):
        return default
    if len(n) > 512 or "\r" in n or "\n" in n:
        return default
    return n


def optional_int(value: str | None) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


def int_list(values: list[str]) -> list[int]:
    return [int(value) for value in values if value]


def get_current_user(request: Request, db: Session) -> User | None:
    user_id = request.cookies.get("sportshop_user")
    if not user_id or not user_id.isdigit():
        return None
    return db.scalar(select(User).where(User.id == int(user_id)).options(joinedload(User.role)))


def require_admin(request: Request, db: Session) -> User | RedirectResponse:
    user = get_current_user(request, db)
    if user is None:
        return RedirectResponse("/login?next=/admin", status_code=303)
    if user.role.name != "admin":
        raise HTTPException(status_code=403, detail="Доступ только для администратора")
    return user


def base_context(request: Request, db: Session) -> dict:
    return {"request": request, "current_user": get_current_user(request, db)}


def seed_database(db: Session) -> None:
    if db.scalar(select(func.count(Product.id))):
        return

    user_role = Role(name="user")
    admin_role = Role(name="admin")
    db.add_all([user_role, admin_role])
    db.flush()
    db.add_all(
        [
            User(
                role_id=admin_role.id,
                username="admin",
                password_hash=password_hash("admin123"),
                full_name="Администратор магазина",
                phone="+70000000001",
                email="admin@sportshop.local",
            ),
            User(
                role_id=user_role.id,
                username="user",
                password_hash=password_hash("user123"),
                full_name="Иван Покупатель",
                phone="+70000000002",
                email="user@sportshop.local",
            ),
        ]
    )

    piece = Unit(name="штука", short_name="шт")
    pair = Unit(name="пара", short_name="пар")
    db.add_all([piece, pair])

    countries = {
        "Россия": Country(name="Россия"),
        "Германия": Country(name="Германия"),
        "США": Country(name="США"),
        "Китай": Country(name="Китай"),
    }
    db.add_all(countries.values())
    db.flush()

    brands = [
        Brand(name="PulseFit", country_id=countries["Россия"].id),
        Brand(name="NordRun", country_id=countries["Германия"].id),
        Brand(name="IronCore", country_id=countries["США"].id),
        Brand(name="AeroSport", country_id=countries["Китай"].id),
        Brand(name="KettlePro", country_id=countries["Россия"].id),
    ]
    db.add_all(brands)

    roots = {
        "Одежда": Category(name="Одежда"),
        "Обувь": Category(name="Обувь"),
        "Инвентарь": Category(name="Инвентарь"),
    }
    db.add_all(roots.values())
    db.flush()
    categories = [
        Category(name="Футболки", parent_id=roots["Одежда"].id),
        Category(name="Кроссовки", parent_id=roots["Обувь"].id),
        Category(name="Гантели", parent_id=roots["Инвентарь"].id),
        Category(name="Гири", parent_id=roots["Инвентарь"].id),
        Category(name="Мячи", parent_id=roots["Инвентарь"].id),
    ]
    db.add_all(categories)
    db.flush()
    category_by_name = {category.name: category for category in categories}
    db.add_all(
        [
            CategoryUnit(category_id=category_by_name["Футболки"].id, unit_id=piece.id),
            CategoryUnit(category_id=category_by_name["Кроссовки"].id, unit_id=pair.id),
            CategoryUnit(category_id=category_by_name["Гантели"].id, unit_id=piece.id),
            CategoryUnit(category_id=category_by_name["Гири"].id, unit_id=piece.id),
            CategoryUnit(category_id=category_by_name["Мячи"].id, unit_id=piece.id),
        ]
    )

    colors = [
        Color(name="Черный", hex_code="#111827"),
        Color(name="Синий", hex_code="#2563eb"),
        Color(name="Красный", hex_code="#dc2626"),
        Color(name="Зеленый", hex_code="#16a34a"),
        Color(name="Белый", hex_code="#f8fafc"),
    ]
    size_seed = {
        "Футболки": ["XS", "S", "M", "L"],
        "Кроссовки": ["42", "43", "44"],
        "Гантели": ["5 кг", "10 кг"],
        "Гири": ["12 кг", "16 кг", "24 кг"],
        "Мячи": ["7 размер"],
    }
    sizes = [
        Size(category_id=category_by_name[category_name].id, name=name)
        for category_name, names in size_seed.items()
        for name in names
    ]
    statuses = [OrderStatus(name="Новый"), OrderStatus(name="Оплачен"), OrderStatus(name="Доставлен")]
    db.add_all(colors + sizes + statuses)

    regions_data = {
        "Свердловская область": {
            "Екатеринбург": ["Ленина", "Малышева", "8 Марта"],
            "Нижний Тагил": ["Мира", "Пархоменко", "Уральская"],
        },
        "Челябинская область": {
            "Челябинск": ["Кирова", "Труда", "Свободы"],
            "Магнитогорск": ["Ленина", "Советская", "Зеленая"],
        },
    }
    for region_name, settlements in regions_data.items():
        region = Region(name=region_name)
        db.add(region)
        db.flush()
        for settlement_name, streets in settlements.items():
            settlement = Settlement(region_id=region.id, name=settlement_name)
            db.add(settlement)
            db.flush()
            db.add_all([Street(settlement_id=settlement.id, name=street) for street in streets])

    db.flush()
    category_by_name = {category.name: category for category in categories}
    brand_by_name = {brand.name: brand for brand in brands}
    color_by_name = {color.name: color for color in colors}
    sizes_by_category_and_name: dict[tuple[int, str], Size] = {(s.category_id, s.name): s for s in sizes}

    attribute_values: dict[tuple[str, str], AttributeValue] = {}
    attribute_seed = {
        "Кроссовки": {
            "Тип кроссовок": ["Беговые", "Тренировочные", "Баскетбольные"],
            "Покрытие": ["Асфальт", "Зал", "Универсальные"],
            "Амортизация": ["Мягкая", "Средняя", "Жесткая"],
        },
        "Футболки": {
            "Тип ткани": ["Синтетика", "Хлопок"],
            "Посадка": ["Свободная", "Приталенная"],
        },
        "Гантели": {
            "Тип снаряда": ["Неопреновая", "Разборная"],
            "Вес": ["5 кг", "10 кг"],
        },
        "Гири": {
            "Вес гири": ["12 кг", "16 кг", "24 кг"],
            "Материал гири": ["Чугун", "Сталь"],
            "Покрытие гири": ["Порошковая краска", "Винил"],
            "Форма ручки": ["Классическая", "Широкая"],
        },
        "Мячи": {
            "Вид спорта": ["Баскетбол", "Футбол"],
            "Покрытие": ["Улица", "Зал"],
        },
    }
    for category_name, groups in attribute_seed.items():
        for type_name, values in groups.items():
            attr_type = AttributeType(category_id=category_by_name[category_name].id, name=type_name)
            db.add(attr_type)
            db.flush()
            for value in values:
                attr_value = AttributeValue(attribute_type_id=attr_type.id, value=value)
                db.add(attr_value)
                db.flush()
                attribute_values[(type_name, value)] = attr_value

    products = [
        {
            "product": Product(
                name="Футболка DryMove",
                short_description="Дышащая тренировочная футболка для зала и пробежек.",
                description=(
                    "Легкая футболка отводит влагу от тела и быстро сохнет после интенсивной тренировки. "
                    "Плоские швы меньше натирают кожу, а удлиненная спинка помогает сохранять комфорт при наклонах."
                ),
                material="92% полиэстер, 8% эластан",
                category_id=category_by_name["Футболки"].id,
                brand_id=brand_by_name["PulseFit"].id,
                unit_id=piece.id,
                image_url="https://images.unsplash.com/photo-1523398002811-999ca8dec234?auto=format&fit=crop&w=900&q=80",
            ),
            "variants": [("Черный", "M", "1890.00", 18), ("Синий", "L", "1890.00", 12)],
            "attributes": [("Тип ткани", "Синтетика"), ("Посадка", "Свободная")],
        },
        {
            "product": Product(
                name="Кроссовки RunAir 3",
                short_description="Беговые кроссовки с мягкой амортизацией для асфальта.",
                description=(
                    "Модель рассчитана на ежедневные пробежки по твердым покрытиям. Пена в средней части подошвы "
                    "смягчает ударную нагрузку, сетчатый верх поддерживает вентиляцию, а пятка стабилизирует стопу."
                ),
                material="Текстильная сетка, искусственная кожа, резиновая подошва",
                category_id=category_by_name["Кроссовки"].id,
                brand_id=brand_by_name["NordRun"].id,
                unit_id=pair.id,
                image_url="https://images.unsplash.com/photo-1542291026-7eec264c27ff?auto=format&fit=crop&w=900&q=80",
            ),
            "variants": [("Красный", "42", "7490.00", 8), ("Синий", "43", "7590.00", 6), ("Черный", "44", "7590.00", 4)],
            "attributes": [("Тип кроссовок", "Беговые"), ("Покрытие", "Асфальт"), ("Амортизация", "Мягкая")],
        },
        {
            "product": Product(
                name="Кроссовки CourtFlex",
                short_description="Устойчивые тренировочные кроссовки для занятий в зале.",
                description=(
                    "Плоская подошва дает хорошую опору при силовых упражнениях и функциональных тренировках. "
                    "Усиленные боковые зоны помогают контролировать стопу при быстрых перемещениях."
                ),
                material="Текстиль, термополиуретан, резина",
                category_id=category_by_name["Кроссовки"].id,
                brand_id=brand_by_name["PulseFit"].id,
                unit_id=pair.id,
                image_url="https://images.unsplash.com/photo-1600185365483-26d7a4cc7519?auto=format&fit=crop&w=900&q=80",
            ),
            "variants": [("Белый", "42", "6890.00", 5), ("Черный", "43", "6890.00", 7)],
            "attributes": [("Тип кроссовок", "Тренировочные"), ("Покрытие", "Зал"), ("Амортизация", "Средняя")],
        },
        {
            "product": Product(
                name="Гантель неопреновая",
                short_description="Компактная гантель с нескользящим покрытием.",
                description=(
                    "Гантель подходит для домашних тренировок, разминки и групповых занятий. "
                    "Неопреновое покрытие приятно лежит в руке и защищает пол от мелких повреждений."
                ),
                material="Чугун, неопреновое покрытие",
                category_id=category_by_name["Гантели"].id,
                brand_id=brand_by_name["IronCore"].id,
                unit_id=piece.id,
                image_url="https://images.unsplash.com/photo-1598971639058-fab3c3109a00?auto=format&fit=crop&w=900&q=80",
            ),
            "variants": [("Зеленый", "5 кг", "1290.00", 20)],
            "attributes": [("Тип снаряда", "Неопреновая"), ("Вес", "5 кг")],
        },
        {
            "product": Product(
                name="Гиря ClassicBell 16",
                short_description="Чугунная гиря 16 кг для силовой и функциональной подготовки.",
                description=(
                    "Гиря подходит для махов, рывков, приседаний и круговых тренировок. "
                    "Порошковое покрытие защищает металл от сколов, а классическая ручка удобна для хвата двумя руками."
                ),
                material="Чугун, порошковая краска",
                category_id=category_by_name["Гири"].id,
                brand_id=brand_by_name["KettlePro"].id,
                unit_id=piece.id,
                image_url="https://images.unsplash.com/photo-1517963628607-235ccdd5476c?auto=format&fit=crop&w=900&q=80",
            ),
            "variants": [("Черный", "16 кг", "3990.00", 9)],
            "attributes": [
                ("Вес гири", "16 кг"),
                ("Материал гири", "Чугун"),
                ("Покрытие гири", "Порошковая краска"),
                ("Форма ручки", "Классическая"),
            ],
        },
        {
            "product": Product(
                name="Баскетбольный мяч Street Pro",
                short_description="Износостойкий мяч для улицы и спортивного зала.",
                description=(
                    "Рельефная поверхность улучшает контроль мяча во время ведения и броска. "
                    "Камера держит давление, а внешнее покрытие рассчитано на частую игру на жестких площадках."
                ),
                material="Композитная резина",
                category_id=category_by_name["Мячи"].id,
                brand_id=brand_by_name["AeroSport"].id,
                unit_id=piece.id,
                image_url="https://images.unsplash.com/photo-1519861531473-9200262188bf?auto=format&fit=crop&w=900&q=80",
            ),
            "variants": [("Красный", "7 размер", "2190.00", 15)],
            "attributes": [("Вид спорта", "Баскетбол"), ("Покрытие", "Улица")],
        },
    ]
    for item in products:
        product = item["product"]
        db.add(product)
        db.flush()
        for color_name, size_name, price, stock in item["variants"]:
            size_key = (product.category_id, size_name)
            size_row = sizes_by_category_and_name.get(size_key)
            if size_row is None:
                raise RuntimeError(f"Размер {size_name!r} не найден для категории товара id={product.category_id}")
            db.add(
                ProductVariant(
                    product_id=product.id,
                    color_id=color_by_name[color_name].id,
                    size_id=size_row.id,
                    price=Decimal(price),
                    stock_quantity=stock,
                )
            )
        for type_name, value in item["attributes"]:
            db.add(ProductAttribute(product_id=product.id, attribute_value_id=attribute_values[(type_name, value)].id))
    db.commit()


def money(value: Decimal | int | float) -> str:
    return f"{Decimal(value):,.2f}".replace(",", " ")


templates.env.filters["money"] = money


def order_preview_thumbs(order: Order, limit: int = 3) -> dict:
    """Уникальные товары в заказе для мини-превью: thumbs, more (сколько сверх limit)."""
    seen: set[int] = set()
    thumbs: list[dict[str, int | str]] = []
    for line in order.items:
        product = line.variant.product
        pid = product.id
        if pid in seen:
            continue
        seen.add(pid)
        if len(thumbs) < limit:
            thumbs.append({"id": pid, "src": product.image_url})
    return {"thumbs": thumbs, "more": max(0, len(seen) - limit)}


templates.env.filters["order_previews"] = order_preview_thumbs


def get_or_create_cart(db: Session, request: Request, response: Response) -> Cart:
    user = get_current_user(request, db)
    session_key = request.cookies.get("sportshop_cart")
    cart = None
    if user:
        cart = db.scalar(select(Cart).where(Cart.user_id == user.id).order_by(Cart.created_at.desc()))
    if cart is None and session_key:
        cart = db.scalar(select(Cart).where(Cart.session_key == session_key))
    if cart is None:
        session_key = uuid4().hex
        cart = Cart(session_key=session_key, user_id=user.id if user else None)
        db.add(cart)
        db.commit()
        db.refresh(cart)
        response.set_cookie("sportshop_cart", session_key, max_age=60 * 60 * 24 * 30, httponly=True)
    elif user and cart.user_id is None:
        cart.user_id = user.id
        db.commit()
    return cart


def cart_summary(cart: Cart) -> tuple[int, Decimal]:
    count = sum(item.quantity for item in cart.items)
    total = sum(item.quantity * item.variant.price for item in cart.items)
    return count, total


def save_uploaded_image(image: UploadFile | None) -> str | None:
    if image is None or not image.filename:
        return None
    suffix = Path(image.filename).suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        raise HTTPException(status_code=400, detail="Можно загружать только изображения jpg, png, webp или gif")
    filename = f"{uuid4().hex}{suffix}"
    target = UPLOAD_DIR / filename
    with target.open("wb") as buffer:
        buffer.write(image.file.read())
    return f"/static/uploads/{filename}"


def validate_category_choices(db: Session, category_id: int, unit_id: int, size_id: int) -> None:
    unit_allowed = db.scalar(
        select(CategoryUnit).where(CategoryUnit.category_id == category_id, CategoryUnit.unit_id == unit_id)
    )
    if unit_allowed is None:
        raise HTTPException(status_code=400, detail="Единица измерения не подходит для выбранной категории")
    size_allowed = db.scalar(select(Size).where(Size.id == size_id, Size.category_id == category_id))
    if size_allowed is None:
        raise HTTPException(status_code=400, detail="Размер не подходит для выбранной категории")


def validate_attribute_values(db: Session, category_id: int, attribute_value_ids: list[int]) -> None:
    if not attribute_value_ids:
        return
    count = db.scalar(
        select(func.count(AttributeValue.id))
        .join(AttributeType, AttributeType.id == AttributeValue.attribute_type_id)
        .where(AttributeType.category_id == category_id, AttributeValue.id.in_(attribute_value_ids))
    )
    if count != len(set(attribute_value_ids)):
        raise HTTPException(status_code=400, detail="Характеристики не подходят для выбранной категории")


def category_descendant_ids(db: Session, category_id: int) -> list[int]:
    """Идентификаторы категорий для фильтрации товаров: лист или все потомки, если выбран родитель."""
    children = list(db.scalars(select(Category.id).where(Category.parent_id == category_id)).all())
    if not children:
        return [category_id]
    stack = list(children)
    result: list[int] = []
    while stack:
        cid = stack.pop()
        result.append(cid)
        stack.extend(db.scalars(select(Category.id).where(Category.parent_id == cid)).all())
    return result


def category_is_leaf(db: Session, category_id: int) -> bool:
    return db.scalar(select(Category.id).where(Category.parent_id == category_id).limit(1)) is None


def catalog_category_filter_data(
    db: Session, category: int | None
) -> tuple[list[Size], list[AttributeType], bool]:
    if category is None:
        return [], [], False
    scope_ids = category_descendant_ids(db, category)
    leaf = category_is_leaf(db, category)
    sizes = list(db.scalars(select(Size).where(Size.category_id.in_(scope_ids)).order_by(Size.name)).all())
    attribute_types: list[AttributeType] = []
    if leaf:
        attribute_types = list(
            db.scalars(
                select(AttributeType)
                .where(AttributeType.category_id == category)
                .options(selectinload(AttributeType.values))
                .order_by(AttributeType.name)
            ).all()
        )
    return sizes, attribute_types, leaf


def leaf_categories(db: Session) -> list[Category]:
    all_cats = list(db.scalars(select(Category).order_by(Category.name)).all())
    has_child = {c.parent_id for c in all_cats if c.parent_id is not None}
    return [c for c in all_cats if c.id not in has_child]


@app.get("/api/catalog/filter-options")
def api_catalog_filter_options(category_id: str | None = None, db: Session = Depends(get_db)):
    cid = optional_int(category_id)
    sizes, attribute_types, _leaf = catalog_category_filter_data(db, cid)
    return {
        "sizes": [{"id": s.id, "name": s.name} for s in sizes],
        "attribute_types": [
            {
                "id": t.id,
                "name": t.name,
                "values": [{"id": v.id, "value": v.value} for v in t.values],
            }
            for t in attribute_types
        ],
    }


@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request, db: Session = Depends(get_db)):
    captcha_token, captcha_question = build_captcha_pair()
    context = base_context(request, db)
    context.update(
        {
            "captcha_token": captcha_token,
            "captcha_question": captcha_question,
            "register_errors": [],
        }
    )
    return templates.TemplateResponse("auth/register.html", context)


@app.post("/register")
def register_user(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    username: str = Form(...),
    password: str = Form(...),
    full_name: str = Form(...),
    phone: str = Form(...),
    email: str = Form(...),
    captcha_token: str = Form(...),
    captcha_answer: str = Form(...),
):
    def form_response(errors: list[str]) -> HTMLResponse:
        ct, cq = build_captcha_pair()
        ctx = base_context(request, db)
        ctx.update({"captcha_token": ct, "captcha_question": cq, "register_errors": errors})
        return templates.TemplateResponse("auth/register.html", ctx, status_code=400)

    if not verify_captcha_token(captcha_token, captcha_answer):
        return form_response(["Неверный ответ на проверочный пример."])
    if not is_valid_phone(phone):
        return form_response(["Укажите корректный номер телефона (например, +79161234567)."])
    if not validate_email_format(email):
        return form_response(["Укажите корректный адрес email."])
    phone_norm = normalize_phone(phone)
    if phone_norm is None:
        return form_response(["Укажите корректный номер телефона (например, +79161234567)."])
    email_clean = email.strip()
    existing = db.scalar(select(User).where((User.username == username) | (User.email == email_clean)))
    if existing:
        return form_response(["Пользователь с таким логином или email уже существует."])
    role = db.scalar(select(Role).where(Role.name == "user"))
    user = User(
        role_id=role.id,
        username=username.strip(),
        password_hash=password_hash(password),
        full_name=full_name.strip(),
        phone=phone_norm,
        email=email_clean,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    redirect = RedirectResponse("/", status_code=303)
    redirect.set_cookie("sportshop_user", str(user.id), max_age=60 * 60 * 24 * 30, httponly=True)
    return redirect


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db), next: str = "/"):
    captcha_token, captcha_question = build_captcha_pair()
    context = base_context(request, db)
    context.update(
        {
            "next": next,
            "captcha_token": captcha_token,
            "captcha_question": captcha_question,
            "login_error": None,
        }
    )
    return templates.TemplateResponse("auth/login.html", context)


@app.post("/login")
def login_user(
    request: Request,
    db: Session = Depends(get_db),
    username: str = Form(...),
    password: str = Form(...),
    next: str = Form("/"),
    captcha_token: str = Form(...),
    captcha_answer: str = Form(...),
):
    def form_error(message: str) -> HTMLResponse:
        ct, cq = build_captcha_pair()
        ctx = base_context(request, db)
        ctx.update({"next": next or "/", "captcha_token": ct, "captcha_question": cq, "login_error": message})
        return templates.TemplateResponse("auth/login.html", ctx, status_code=400)

    if not verify_captcha_token(captcha_token, captcha_answer):
        return form_error("Неверный ответ на проверочный пример.")
    user = db.scalar(select(User).where(User.username == username).options(joinedload(User.role)))
    if user is None or not verify_password(password, user.password_hash):
        return form_error("Неверный логин или пароль.")
    redirect = RedirectResponse(next or "/", status_code=303)
    redirect.set_cookie("sportshop_user", str(user.id), max_age=60 * 60 * 24 * 30, httponly=True)
    return redirect


@app.get("/logout")
def logout_user():
    redirect = RedirectResponse("/", status_code=303)
    redirect.delete_cookie("sportshop_user")
    return redirect


@app.get("/", response_class=HTMLResponse)
def catalog(
    request: Request,
    db: Session = Depends(get_db),
    category_id: str | None = None,
    brand_id: str | None = None,
    country_id: str | None = None,
    color_id: str | None = None,
    size_id: str | None = None,
    q: str = "",
    attribute_value_ids: list[str] = Query(default=[]),
):
    category = optional_int(category_id)
    brand = optional_int(brand_id)
    country = optional_int(country_id)
    color = optional_int(color_id)
    size = optional_int(size_id)
    selected_attributes = int_list(attribute_value_ids)

    scope_category_ids: list[int] | None = None
    sizes: list[Size] = []
    attribute_types: list[AttributeType] = []
    leaf_for_attributes = False
    if category:
        scope_category_ids = category_descendant_ids(db, category)
        sizes, attribute_types, leaf = catalog_category_filter_data(db, category)
        if not leaf:
            selected_attributes = []

    query = select(Product).options(
        joinedload(Product.category),
        joinedload(Product.brand).joinedload(Brand.country),
        joinedload(Product.unit),
        selectinload(Product.attributes).joinedload(ProductAttribute.attribute_value).joinedload(AttributeValue.attribute_type),
        selectinload(Product.variants).joinedload(ProductVariant.color),
        selectinload(Product.variants).joinedload(ProductVariant.size),
    )
    if scope_category_ids is not None:
        query = query.where(Product.category_id.in_(scope_category_ids))
    if brand:
        query = query.where(Product.brand_id == brand)
    if country:
        query = query.join(Product.brand).where(Brand.country_id == country)
    products = db.scalars(query).unique().all()
    if color:
        products = [product for product in products if any(v.color_id == color for v in product.variants)]
    if size:
        products = [product for product in products if any(v.size_id == size for v in product.variants)]
    if selected_attributes:
        selected = set(selected_attributes)
        products = [
            product
            for product in products
            if selected.issubset({attribute.attribute_value_id for attribute in product.attributes})
        ]
    if q.strip():
        needle = q.strip().lower()
        products = [
            product
            for product in products
            if needle in product.name.lower()
            or needle in product.short_description.lower()
            or needle in product.description.lower()
            or needle in product.brand.name.lower()
        ]

    categories = db.scalars(select(Category).order_by(Category.name)).all()
    brands = db.scalars(select(Brand).options(joinedload(Brand.country)).order_by(Brand.name)).all()
    countries = db.scalars(select(Country).order_by(Country.name)).all()
    colors = db.scalars(select(Color).order_by(Color.name)).all()
    allowed_size_ids = {s.id for s in sizes}
    if category is None:
        size = None
    elif size is not None and size not in allowed_size_ids:
        size = None

    context = base_context(request, db)
    context.update(
        {
            "products": products,
            "categories": categories,
            "brands": brands,
            "countries": countries,
            "colors": colors,
            "sizes": sizes,
            "attribute_types": attribute_types,
            "selected_category": category,
            "selected_brand": brand,
            "selected_country": country,
            "selected_color": color,
            "selected_size": size,
            "selected_q": q,
            "selected_attribute_values": selected_attributes,
        }
    )
    return templates.TemplateResponse("catalog.html", context)


@app.get("/product/{product_id}", response_class=HTMLResponse)
def product_detail(product_id: int, request: Request, db: Session = Depends(get_db)):
    product = db.scalar(
        select(Product)
        .where(Product.id == product_id)
        .options(
            joinedload(Product.category),
            joinedload(Product.brand).joinedload(Brand.country),
            joinedload(Product.unit),
            selectinload(Product.attributes).joinedload(ProductAttribute.attribute_value).joinedload(AttributeValue.attribute_type),
            selectinload(Product.variants).joinedload(ProductVariant.color),
            selectinload(Product.variants).joinedload(ProductVariant.size),
        )
    )
    if product is None:
        raise HTTPException(status_code=404)
    context = base_context(request, db)
    context["product"] = product
    return templates.TemplateResponse("product.html", context)


@app.post("/cart/add")
def add_to_cart(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    variant_id: int = Form(...),
    quantity: int = Form(1),
    next: str = Form(""),
):
    user = get_current_user(request, db)
    if user is None:
        return RedirectResponse("/login?next=/cart", status_code=303)
    if user.role.name == "admin":
        raise HTTPException(status_code=403, detail="Администратор не совершает покупки через витрину")
    variant = db.get(ProductVariant, variant_id)
    if variant is None or variant.stock_quantity <= 0:
        raise HTTPException(status_code=400, detail="Товар недоступен")
    cart = get_or_create_cart(db, request, response)
    quantity = max(1, min(quantity, variant.stock_quantity))
    item = db.scalar(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.variant_id == variant_id))
    if item:
        item.quantity = min(item.quantity + quantity, variant.stock_quantity)
    else:
        db.add(CartItem(cart_id=cart.id, variant_id=variant_id, quantity=quantity))
    db.commit()
    dest = safe_internal_path(next, "/cart")
    redirect = RedirectResponse(dest, status_code=303)
    redirect.raw_headers.extend(response.raw_headers)
    return redirect


@app.get("/cart", response_class=HTMLResponse)
def cart_page(request: Request, response: Response, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if user is None:
        return RedirectResponse("/login?next=/cart", status_code=303)
    if user.role.name == "admin":
        return RedirectResponse("/admin", status_code=303)
    cart = get_or_create_cart(db, request, response)
    cart = db.scalar(
        select(Cart)
        .where(Cart.id == cart.id)
        .options(
            selectinload(Cart.items).joinedload(CartItem.variant).joinedload(ProductVariant.product),
            selectinload(Cart.items).joinedload(CartItem.variant).joinedload(ProductVariant.color),
            selectinload(Cart.items).joinedload(CartItem.variant).joinedload(ProductVariant.size),
        )
    )
    count, total = cart_summary(cart)
    context = base_context(request, db)
    context.update({"cart": cart, "count": count, "total": total})
    page = templates.TemplateResponse("cart.html", context)
    page.raw_headers.extend(response.raw_headers)
    return page


@app.post("/cart/update")
def update_cart(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    item_id: int = Form(...),
    quantity: int = Form(...),
):
    user = get_current_user(request, db)
    if user is None:
        return RedirectResponse("/login?next=/cart", status_code=303)
    if user.role.name == "admin":
        if request_wants_json(request):
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        return RedirectResponse("/admin", status_code=303)
    item = db.scalar(
        select(CartItem)
        .join(Cart, Cart.id == CartItem.cart_id)
        .where(CartItem.id == item_id, Cart.user_id == user.id)
        .options(joinedload(CartItem.variant))
    )
    if item is None:
        raise HTTPException(status_code=404)
    stock = item.variant.stock_quantity
    unit_price = item.variant.price
    removed = False
    if quantity <= 0 or stock <= 0:
        db.delete(item)
        removed = True
        final_qty = 0
        line_total = Decimal(0)
    else:
        item.quantity = min(max(1, quantity), stock)
        final_qty = item.quantity
        line_total = item.quantity * unit_price
    db.commit()
    if request_wants_json(request):
        cart = get_or_create_cart(db, request, response)
        cart = db.scalar(
            select(Cart).where(Cart.id == cart.id).options(selectinload(Cart.items).joinedload(CartItem.variant))
        )
        count, total = cart_summary(cart)
        return JSONResponse(
            {
                "ok": True,
                "removed": removed,
                "item_id": item_id,
                "quantity": final_qty,
                "line_total": money(line_total),
                "count": count,
                "total": money(total),
            }
        )
    return RedirectResponse("/cart", status_code=303)


@app.post("/cart/remove")
def remove_cart_item(request: Request, response: Response, db: Session = Depends(get_db), item_id: int = Form(...)):
    user = get_current_user(request, db)
    if user is None:
        return RedirectResponse("/login?next=/cart", status_code=303)
    if user.role.name == "admin":
        if request_wants_json(request):
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        return RedirectResponse("/admin", status_code=303)
    item = db.scalar(
        select(CartItem).join(Cart, Cart.id == CartItem.cart_id).where(CartItem.id == item_id, Cart.user_id == user.id)
    )
    if item is None:
        raise HTTPException(status_code=404)
    db.delete(item)
    db.commit()
    if request_wants_json(request):
        cart = get_or_create_cart(db, request, response)
        cart = db.scalar(
            select(Cart).where(Cart.id == cart.id).options(selectinload(Cart.items).joinedload(CartItem.variant))
        )
        count, total = cart_summary(cart)
        return JSONResponse({"ok": True, "item_id": item_id, "count": count, "total": money(total)})
    return RedirectResponse("/cart", status_code=303)


@app.get("/checkout", response_class=HTMLResponse)
def checkout_page(request: Request, response: Response, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if user is None:
        return RedirectResponse("/login?next=/checkout", status_code=303)
    if user.role.name == "admin":
        return RedirectResponse("/admin", status_code=303)
    cart = get_or_create_cart(db, request, response)
    cart = db.scalar(select(Cart).where(Cart.id == cart.id).options(selectinload(Cart.items).joinedload(CartItem.variant)))
    if not cart.items:
        return RedirectResponse("/cart", status_code=303)
    regions = db.scalars(select(Region).order_by(Region.name)).all()
    context = base_context(request, db)
    context.update({"regions": regions, "user": user})
    page = templates.TemplateResponse("checkout.html", context)
    page.raw_headers.extend(response.raw_headers)
    return page


@app.post("/checkout")
def create_order(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    full_name: str = Form(...),
    phone: str = Form(...),
    email: str = Form(""),
    region_id: int = Form(...),
    settlement_id: int = Form(...),
    street_id: int = Form(...),
    house: str = Form(...),
    apartment: str = Form(""),
    postal_code: str = Form(""),
):
    user = get_current_user(request, db)
    if user is None:
        return RedirectResponse("/login?next=/checkout", status_code=303)
    if user.role.name == "admin":
        return RedirectResponse("/admin", status_code=303)
    cart = get_or_create_cart(db, request, response)
    cart = db.scalar(
        select(Cart)
        .where(Cart.id == cart.id)
        .options(selectinload(Cart.items).joinedload(CartItem.variant))
    )
    if not cart.items:
        return RedirectResponse("/cart", status_code=303)

    total = sum(item.quantity * item.variant.price for item in cart.items)
    customer = Customer(user_id=user.id, full_name=full_name, phone=phone, email=email or None)
    db.add(customer)
    db.flush()
    address = DeliveryAddress(
        customer_id=customer.id,
        region_id=region_id,
        settlement_id=settlement_id,
        street_id=street_id,
        house=house,
        apartment=apartment or None,
        postal_code=postal_code or None,
    )
    db.add(address)
    db.flush()
    status = db.scalar(select(OrderStatus).where(OrderStatus.name == "Новый"))
    order = Order(
        customer_id=customer.id,
        delivery_address_id=address.id,
        status_id=status.id,
        total_amount=total,
    )
    db.add(order)
    db.flush()
    for item in cart.items:
        if item.quantity > item.variant.stock_quantity:
            raise HTTPException(status_code=400, detail="На складе недостаточно товара")
        item.variant.stock_quantity -= item.quantity
        db.add(OrderItem(order_id=order.id, variant_id=item.variant_id, quantity=item.quantity, unit_price=item.variant.price))
        db.delete(item)
    db.commit()
    return RedirectResponse(f"/order/{order.id}", status_code=303)


@app.get("/account/orders", response_class=HTMLResponse)
def account_orders(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if user is None:
        return RedirectResponse("/login?next=/account/orders", status_code=303)
    if user.role.name == "admin":
        return RedirectResponse("/admin", status_code=303)
    orders = db.scalars(
        select(Order)
        .join(Customer, Customer.id == Order.customer_id)
        .where(Customer.user_id == user.id)
        .options(
            joinedload(Order.status),
            joinedload(Order.customer),
            selectinload(Order.items).joinedload(OrderItem.variant).joinedload(ProductVariant.product),
        )
        .order_by(Order.created_at.desc())
    ).all()
    context = base_context(request, db)
    context["orders"] = orders
    return templates.TemplateResponse("account/orders.html", context)


@app.get("/order/{order_id}", response_class=HTMLResponse)
def order_success(order_id: int, request: Request, db: Session = Depends(get_db)):
    order = db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .options(
            joinedload(Order.customer),
            joinedload(Order.delivery_address).joinedload(DeliveryAddress.region),
            joinedload(Order.delivery_address).joinedload(DeliveryAddress.settlement),
            joinedload(Order.delivery_address).joinedload(DeliveryAddress.street),
            selectinload(Order.items).joinedload(OrderItem.variant).joinedload(ProductVariant.product),
            selectinload(Order.items).joinedload(OrderItem.variant).joinedload(ProductVariant.color),
            selectinload(Order.items).joinedload(OrderItem.variant).joinedload(ProductVariant.size),
        )
    )
    if order is None:
        raise HTTPException(status_code=404)
    viewer = get_current_user(request, db)
    if viewer is None or (viewer.role.name != "admin" and order.customer.user_id != viewer.id):
        raise HTTPException(status_code=404, detail="Заказ не найден")
    context = base_context(request, db)
    context["order"] = order
    return templates.TemplateResponse("order_success.html", context)


@app.get("/api/locations/settlements/{region_id}")
def settlements(region_id: int, db: Session = Depends(get_db)):
    rows = db.scalars(select(Settlement).where(Settlement.region_id == region_id).order_by(Settlement.name)).all()
    return [{"id": row.id, "name": f"{row.settlement_type} {row.name}"} for row in rows]


@app.get("/api/locations/streets/{settlement_id}")
def streets(settlement_id: int, db: Session = Depends(get_db)):
    rows = db.scalars(select(Street).where(Street.settlement_id == settlement_id).order_by(Street.name)).all()
    return [{"id": row.id, "name": f"{row.street_type} {row.name}"} for row in rows]


@app.get("/admin", response_class=HTMLResponse)
def admin_dashboard(request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    orders_count = db.scalar(select(func.count(Order.id))) or 0
    revenue = db.scalar(select(func.coalesce(func.sum(Order.total_amount), 0))) or Decimal("0")
    sold_items = db.scalar(select(func.coalesce(func.sum(OrderItem.quantity), 0))) or 0
    products_count = db.scalar(select(func.count(Product.id))) or 0
    users_count = db.scalar(select(func.count(User.id))) or 0
    latest_orders = db.scalars(
        select(Order).options(joinedload(Order.customer), joinedload(Order.status)).order_by(Order.created_at.desc()).limit(6)
    ).all()
    top_products = db.execute(
        select(Product.name, func.sum(OrderItem.quantity).label("qty"), func.sum(OrderItem.quantity * OrderItem.unit_price).label("amount"))
        .join(ProductVariant, ProductVariant.product_id == Product.id)
        .join(OrderItem, OrderItem.variant_id == ProductVariant.id)
        .group_by(Product.id)
        .order_by(func.sum(OrderItem.quantity).desc())
        .limit(5)
    ).all()
    products = db.scalars(
        select(Product)
        .options(
            joinedload(Product.category),
            joinedload(Product.brand).joinedload(Brand.country),
            joinedload(Product.unit),
            selectinload(Product.variants).joinedload(ProductVariant.color),
            selectinload(Product.variants).joinedload(ProductVariant.size),
        )
        .order_by(Product.created_at.desc())
    ).all()
    context = base_context(request, db)
    context.update(
        {
            "orders_count": orders_count,
            "revenue": revenue,
            "sold_items": sold_items,
            "products_count": products_count,
            "users_count": users_count,
            "latest_orders": latest_orders,
            "top_products": top_products,
            "products": products,
        }
    )
    return templates.TemplateResponse("admin/dashboard.html", context)


@app.get("/admin/products/new", response_class=HTMLResponse)
def new_product_page(request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    return templates.TemplateResponse("admin/product_form.html", admin_form_context(request, db))


@app.post("/admin/products/new")
def create_product_admin(
    request: Request,
    db: Session = Depends(get_db),
    name: str = Form(...),
    short_description: str = Form(...),
    description: str = Form(...),
    material: str = Form(...),
    photo: UploadFile | None = File(None),
    category_id: int = Form(...),
    brand_id: int = Form(...),
    unit_id: int = Form(...),
    color_id: int = Form(...),
    size_id: int = Form(...),
    price: Decimal = Form(...),
    stock_quantity: int = Form(...),
    attribute_value_ids: list[int] = Form(default=[]),
):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    validate_category_choices(db, category_id, unit_id, size_id)
    validate_attribute_values(db, category_id, attribute_value_ids)
    image_src = save_uploaded_image(photo)
    if not image_src:
        raise HTTPException(status_code=400, detail="Загрузите фотографию товара")
    product = Product(
        name=name,
        short_description=short_description,
        description=description,
        material=material,
        image_url=image_src,
        category_id=category_id,
        brand_id=brand_id,
        unit_id=unit_id,
    )
    db.add(product)
    db.flush()
    db.add(ProductVariant(product_id=product.id, color_id=color_id, size_id=size_id, price=price, stock_quantity=stock_quantity))
    for attribute_value_id in attribute_value_ids:
        db.add(ProductAttribute(product_id=product.id, attribute_value_id=attribute_value_id))
    db.commit()
    return RedirectResponse("/admin", status_code=303)


@app.get("/admin/products/{product_id}/edit", response_class=HTMLResponse)
def edit_product_page(product_id: int, request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    product = db.scalar(
        select(Product)
        .where(Product.id == product_id)
        .options(
            selectinload(Product.attributes).joinedload(ProductAttribute.attribute_value),
            selectinload(Product.variants).joinedload(ProductVariant.color),
            selectinload(Product.variants).joinedload(ProductVariant.size),
        )
    )
    if product is None:
        raise HTTPException(status_code=404)
    context = admin_form_context(request, db)
    context["product"] = product
    context["variant"] = product.variants[0] if product.variants else None
    context["selected_attribute_values"] = [attribute.attribute_value_id for attribute in product.attributes]
    context["form_action"] = f"/admin/products/{product.id}/edit"
    context["is_edit"] = True
    return templates.TemplateResponse("admin/product_form.html", context)


@app.post("/admin/products/{product_id}/edit")
def update_product_admin(
    product_id: int,
    request: Request,
    db: Session = Depends(get_db),
    name: str = Form(...),
    short_description: str = Form(...),
    description: str = Form(...),
    material: str = Form(...),
    photo: UploadFile | None = File(None),
    category_id: int = Form(...),
    brand_id: int = Form(...),
    unit_id: int = Form(...),
    color_id: int = Form(...),
    size_id: int = Form(...),
    price: Decimal = Form(...),
    stock_quantity: int = Form(...),
    attribute_value_ids: list[int] = Form(default=[]),
):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    validate_category_choices(db, category_id, unit_id, size_id)
    validate_attribute_values(db, category_id, attribute_value_ids)
    product = db.scalar(
        select(Product)
        .where(Product.id == product_id)
        .options(selectinload(Product.attributes), selectinload(Product.variants))
    )
    if product is None:
        raise HTTPException(status_code=404)
    product.name = name
    product.short_description = short_description
    product.description = description
    product.material = material
    product.category_id = category_id
    product.brand_id = brand_id
    product.unit_id = unit_id
    uploaded = save_uploaded_image(photo)
    if uploaded:
        product.image_url = uploaded

    variant = product.variants[0] if product.variants else None
    if variant is None:
        db.add(ProductVariant(product_id=product.id, color_id=color_id, size_id=size_id, price=price, stock_quantity=stock_quantity))
    else:
        variant.color_id = color_id
        variant.size_id = size_id
        variant.price = price
        variant.stock_quantity = stock_quantity

    for attribute in list(product.attributes):
        db.delete(attribute)
    db.flush()
    for attribute_value_id in attribute_value_ids:
        db.add(ProductAttribute(product_id=product.id, attribute_value_id=attribute_value_id))
    db.commit()
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/products/{product_id}/delete")
def delete_product_admin(product_id: int, request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404)
    has_sales = db.scalar(
        select(func.count(OrderItem.id))
        .join(ProductVariant, ProductVariant.id == OrderItem.variant_id)
        .where(ProductVariant.product_id == product_id)
    )
    if has_sales:
        raise HTTPException(status_code=400, detail="Товар уже есть в заказах, удаление запрещено")
    db.delete(product)
    db.commit()
    return RedirectResponse("/admin", status_code=303)


@app.get("/admin/references", response_class=HTMLResponse)
def admin_references_page(request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    categories = db.scalars(select(Category).order_by(Category.name)).all()
    context = base_context(request, db)
    context.update(
        {
            "categories": categories,
            "leaf_categories": leaf_categories(db),
            "units": db.scalars(select(Unit).order_by(Unit.name)).all(),
            "countries": db.scalars(select(Country).order_by(Country.name)).all(),
        }
    )
    return templates.TemplateResponse("admin/references.html", context)


@app.post("/admin/references/category")
def admin_create_category(
    request: Request,
    db: Session = Depends(get_db),
    name: str = Form(...),
    unit_id: int = Form(...),
    parent_id: str = Form(""),
    size_lines: str = Form(""),
):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Укажите название")
    parent = optional_int(parent_id)
    if parent is not None and db.get(Category, parent) is None:
        raise HTTPException(status_code=400, detail="Родительская категория не найдена")
    if db.get(Unit, unit_id) is None:
        raise HTTPException(status_code=400, detail="Единица измерения не найдена")
    existing = db.scalar(select(Category).where(Category.name == name))
    if existing:
        raise HTTPException(status_code=400, detail="Категория с таким названием уже есть")
    category = Category(name=name, parent_id=parent)
    db.add(category)
    db.flush()
    db.add(CategoryUnit(category_id=category.id, unit_id=unit_id))
    for line in size_lines.splitlines():
        label = line.strip()
        if label:
            db.add(Size(category_id=category.id, name=label))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Не удалось сохранить категорию")
    return RedirectResponse("/admin/references", status_code=303)


@app.post("/admin/references/country")
def admin_create_country(request: Request, db: Session = Depends(get_db), name: str = Form(...)):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Укажите название страны")
    existing = db.scalar(select(Country).where(Country.name == name))
    if existing:
        raise HTTPException(status_code=400, detail="Страна с таким названием уже есть")
    db.add(Country(name=name))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Не удалось сохранить страну")
    return RedirectResponse("/admin/references", status_code=303)


@app.post("/admin/references/unit")
def admin_create_unit(request: Request, db: Session = Depends(get_db), name: str = Form(...), short_name: str = Form(...)):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    name, short_name = name.strip(), short_name.strip()
    if not name or not short_name:
        raise HTTPException(status_code=400, detail="Заполните название и краткое обозначение")
    db.add(Unit(name=name, short_name=short_name))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Такая единица уже существует")
    return RedirectResponse("/admin/references", status_code=303)


@app.post("/admin/references/brand")
def admin_create_brand(
    request: Request,
    db: Session = Depends(get_db),
    name: str = Form(...),
    country_id: str = Form(""),
):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Укажите название бренда")
    cid = optional_int(country_id)
    if cid is not None and db.get(Country, cid) is None:
        raise HTTPException(status_code=400, detail="Страна не найдена")
    existing = db.scalar(select(Brand).where(Brand.name == name))
    if existing:
        raise HTTPException(status_code=400, detail="Бренд с таким названием уже есть")
    db.add(Brand(name=name, country_id=cid))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Не удалось сохранить бренд")
    return RedirectResponse("/admin/references", status_code=303)


@app.post("/admin/references/characteristic")
def admin_create_characteristic(
    request: Request,
    db: Session = Depends(get_db),
    category_id: int = Form(...),
    type_name: str = Form(...),
    value_lines: str = Form(...),
):
    admin = require_admin(request, db)
    if isinstance(admin, RedirectResponse):
        return admin
    if not category_is_leaf(db, category_id):
        raise HTTPException(status_code=400, detail="Характеристики задаются для конечной категории без подкатегорий")
    type_name = type_name.strip()
    if not type_name:
        raise HTTPException(status_code=400, detail="Укажите название характеристики")
    lines = [line.strip() for line in value_lines.splitlines() if line.strip()]
    if not lines:
        raise HTTPException(status_code=400, detail="Добавьте хотя бы одно значение")
    attr_type = AttributeType(category_id=category_id, name=type_name)
    db.add(attr_type)
    db.flush()
    for value in lines:
        db.add(AttributeValue(attribute_type_id=attr_type.id, value=value))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Такая характеристика или значение уже есть")
    return RedirectResponse("/admin/references", status_code=303)


def admin_form_context(request: Request, db: Session) -> dict:
    context = base_context(request, db)
    context.update(
        {
            "form_action": "/admin/products/new",
            "is_edit": False,
            "product": None,
            "variant": None,
            "selected_attribute_values": [],
            "categories": db.scalars(select(Category).order_by(Category.name)).all(),
            "brands": db.scalars(select(Brand).options(joinedload(Brand.country)).order_by(Brand.name)).all(),
            "countries": db.scalars(select(Country).order_by(Country.name)).all(),
            "units": db.scalars(select(Unit).options(selectinload(Unit.categories)).order_by(Unit.name)).all(),
            "colors": db.scalars(select(Color).order_by(Color.name)).all(),
            "sizes": db.scalars(select(Size).options(joinedload(Size.category)).order_by(Size.name)).all(),
            "attribute_types": db.scalars(
                select(AttributeType).options(selectinload(AttributeType.values), joinedload(AttributeType.category)).order_by(AttributeType.name)
            ).all(),
        }
    )
    return context
