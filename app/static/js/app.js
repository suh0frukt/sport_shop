const regionSelect = document.querySelector("#region-select");
const settlementSelect = document.querySelector("#settlement-select");
const streetSelect = document.querySelector("#street-select");

function setOptions(select, rows, placeholder) {
    select.innerHTML = "";
    const first = document.createElement("option");
    first.value = "";
    first.textContent = placeholder;
    select.appendChild(first);
    rows.forEach((row) => {
        const option = document.createElement("option");
        option.value = row.id;
        option.textContent = row.name;
        select.appendChild(option);
    });
    select.disabled = rows.length === 0;
}

if (regionSelect && settlementSelect && streetSelect) {
    regionSelect.addEventListener("change", async () => {
        setOptions(settlementSelect, [], "Загрузка...");
        setOptions(streetSelect, [], "Сначала выберите населенный пункт");
        if (!regionSelect.value) {
            setOptions(settlementSelect, [], "Сначала выберите область");
            return;
        }
        const response = await fetch(`/api/locations/settlements/${regionSelect.value}`);
        const rows = await response.json();
        setOptions(settlementSelect, rows, "Выберите населенный пункт");
    });

    settlementSelect.addEventListener("change", async () => {
        setOptions(streetSelect, [], "Загрузка...");
        if (!settlementSelect.value) {
            setOptions(streetSelect, [], "Сначала выберите населенный пункт");
            return;
        }
        const response = await fetch(`/api/locations/streets/${settlementSelect.value}`);
        const rows = await response.json();
        setOptions(streetSelect, rows, "Выберите улицу");
    });
}

const adminCategorySelect = document.querySelector('form[action="/admin/products/new"] select[name="category_id"]');
const adminEditCategorySelect = document.querySelector('form[action*="/admin/products/"] select[name="category_id"]');
const activeAdminCategorySelect = adminCategorySelect || adminEditCategorySelect;
const adminUnitSelect = document.querySelector('select[name="unit_id"]');
const adminSizeSelect = document.querySelector('select[name="size_id"]');
const attributeGroups = document.querySelectorAll(".attribute-group");

function syncAdminAttributes() {
    if (!activeAdminCategorySelect) {
        return;
    }
    const categoryId = activeAdminCategorySelect.value;
    attributeGroups.forEach((group) => {
        const isActive = group.dataset.categoryId === categoryId;
        group.hidden = !isActive;
        group.querySelectorAll('input[type="checkbox"]').forEach((checkbox) => {
            checkbox.disabled = !isActive;
            if (!isActive) {
                checkbox.checked = false;
            }
        });
    });
    filterSelectOptions(adminUnitSelect, (option) => option.dataset.categoryIds?.split(",").includes(categoryId));
    filterSelectOptions(adminSizeSelect, (option) => option.dataset.categoryId === categoryId);
}

function filterSelectOptions(select, predicate) {
    if (!select) {
        return;
    }
    let selectedVisible = false;
    Array.from(select.options).forEach((option) => {
        const visible = predicate(option);
        option.hidden = !visible;
        option.disabled = !visible;
        if (option.selected && visible) {
            selectedVisible = true;
        }
    });
    if (!selectedVisible) {
        const firstVisible = Array.from(select.options).find((option) => !option.disabled);
        if (firstVisible) {
            firstVisible.selected = true;
        }
    }
}

if (activeAdminCategorySelect) {
    activeAdminCategorySelect.addEventListener("change", syncAdminAttributes);
    syncAdminAttributes();
}

const catalogCategorySelect = document.querySelector("#catalog-category-select");
const catalogSizeSelect = document.querySelector("#catalog-size-select");
const catalogAttrMount = document.querySelector("#catalog-attribute-filters");

function fillCatalogFilterOptions(data) {
    if (!catalogSizeSelect) {
        return;
    }
    catalogSizeSelect.innerHTML = "";
    const opt0 = document.createElement("option");
    opt0.value = "";
    opt0.textContent = "Все";
    catalogSizeSelect.appendChild(opt0);
    (data.sizes || []).forEach((s) => {
        const o = document.createElement("option");
        o.value = String(s.id);
        o.textContent = s.name;
        catalogSizeSelect.appendChild(o);
    });
    const hasCategory = Boolean(catalogCategorySelect && catalogCategorySelect.value);
    catalogSizeSelect.disabled = !hasCategory;

    if (!catalogAttrMount) {
        return;
    }
    catalogAttrMount.innerHTML = "";
    (data.attribute_types || []).forEach((at) => {
        const fs = document.createElement("fieldset");
        fs.className = "filter-group";
        const leg = document.createElement("legend");
        leg.textContent = at.name;
        fs.appendChild(leg);
        at.values.forEach((v) => {
            const lab = document.createElement("label");
            lab.className = "check-row";
            const inp = document.createElement("input");
            inp.type = "checkbox";
            inp.name = "attribute_value_ids";
            inp.value = String(v.id);
            lab.appendChild(inp);
            lab.appendChild(document.createTextNode(` ${v.value}`));
            fs.appendChild(lab);
        });
        catalogAttrMount.appendChild(fs);
    });
    if (!(data.attribute_types || []).length) {
        catalogAttrMount.classList.add("catalog-attribute-panel--empty");
    } else {
        catalogAttrMount.classList.remove("catalog-attribute-panel--empty");
    }
}

if (catalogCategorySelect && catalogSizeSelect) {
    catalogCategorySelect.addEventListener("change", async () => {
        const cid = catalogCategorySelect.value;
        const url = cid ? `/api/catalog/filter-options?category_id=${encodeURIComponent(cid)}` : "/api/catalog/filter-options";
        try {
            const response = await fetch(url);
            if (!response.ok) {
                throw new Error("bad response");
            }
            const data = await response.json();
            fillCatalogFilterOptions(data);
        } catch {
            catalogSizeSelect.disabled = true;
        }
    });
}

const variantSelectEl = document.querySelector("#product-variant-select");
const quantityInputEl = document.querySelector("#product-quantity-input");

function syncProductQuantityCap() {
    if (!variantSelectEl || !quantityInputEl) {
        return;
    }
    const opt = variantSelectEl.selectedOptions[0];
    if (!opt) {
        return;
    }
    const stock = parseInt(opt.dataset.stock || "0", 10);
    quantityInputEl.max = String(Math.max(1, stock));
    quantityInputEl.min = "1";
    if (stock <= 0) {
        quantityInputEl.value = "1";
        quantityInputEl.disabled = true;
        return;
    }
    quantityInputEl.disabled = false;
    let q = parseInt(quantityInputEl.value, 10);
    if (Number.isNaN(q) || q < 1) {
        q = 1;
    }
    if (q > stock) {
        q = stock;
    }
    quantityInputEl.value = String(q);
}

if (variantSelectEl && quantityInputEl) {
    variantSelectEl.addEventListener("change", syncProductQuantityCap);
    syncProductQuantityCap();
}

function formatMoneyAmount(amount) {
    const n = Number(amount);
    if (Number.isNaN(n)) {
        return "0.00";
    }
    const [intPart, frac = "00"] = n.toFixed(2).split(".");
    const withSpaces = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    return `${withSpaces}.${frac}`;
}

function recalculateCartTotalsFromDom() {
    const rows = document.querySelectorAll(".cart-row");
    let count = 0;
    let sum = 0;
    rows.forEach((row) => {
        const input = row.querySelector(".cart-qty-input");
        const unit = Number(row.dataset.unitPrice);
        const max = Number(row.dataset.stockMax) || 0;
        let q = parseInt(input?.value, 10);
        if (Number.isNaN(q)) {
            q = 0;
        }
        q = Math.min(Math.max(0, q), max);
        count += q;
        sum += q * unit;
        const lineEl = row.querySelector(".cart-line-total");
        if (lineEl) {
            lineEl.textContent = formatMoneyAmount(q * unit);
        }
    });
    const countEl = document.querySelector("#cart-summary-count");
    const totalEl = document.querySelector("#cart-summary-total");
    if (countEl) {
        countEl.textContent = String(count);
    }
    if (totalEl) {
        totalEl.textContent = formatMoneyAmount(sum);
    }
}

const cartQtySyncTimers = new Map();

async function syncCartQuantityForm(form) {
    const itemId = form.querySelector('input[name="item_id"]')?.value;
    const qtyInput = form.querySelector(".cart-qty-input");
    const row = form.closest(".cart-row");
    if (!itemId || !qtyInput || !row) {
        return;
    }
    const max = Number(row.dataset.stockMax) || 0;
    let q = parseInt(String(qtyInput.value).trim(), 10);
    if (Number.isNaN(q)) {
        q = 1;
    }
    q = Math.min(Math.max(0, q), max);
    const body = new FormData();
    body.append("item_id", itemId);
    body.append("quantity", String(q));
    try {
        const response = await fetch("/cart/update", {
            method: "POST",
            body,
            headers: { Accept: "application/json" },
        });
        if (!response.ok) {
            return;
        }
        const data = await response.json();
        if (!data.ok) {
            return;
        }
        const countEl = document.querySelector("#cart-summary-count");
        const totalEl = document.querySelector("#cart-summary-total");
        if (countEl) {
            countEl.textContent = String(data.count);
        }
        if (totalEl) {
            totalEl.textContent = data.total;
        }
        if (data.removed) {
            row.remove();
            if (data.count === 0) {
                window.location.reload();
            }
            return;
        }
        qtyInput.value = String(data.quantity);
        const lineEl = row.querySelector(".cart-line-total");
        if (lineEl) {
            lineEl.textContent = data.line_total;
        }
    } catch {
        /* ignore */
    }
}

function scheduleCartQuantitySync(form) {
    const itemId = form.querySelector('input[name="item_id"]')?.value;
    if (!itemId) {
        return;
    }
    const prev = cartQtySyncTimers.get(itemId);
    if (prev) {
        clearTimeout(prev);
    }
    cartQtySyncTimers.set(
        itemId,
        setTimeout(() => {
            cartQtySyncTimers.delete(itemId);
            syncCartQuantityForm(form);
        }, 400),
    );
}

const cartTable = document.querySelector("#cart-table");
if (cartTable) {
    cartTable.querySelectorAll(".cart-qty-form").forEach((form) => {
        form.addEventListener("submit", (e) => {
            e.preventDefault();
            syncCartQuantityForm(form);
        });
        const input = form.querySelector(".cart-qty-input");
        if (input) {
            input.addEventListener("input", () => {
                recalculateCartTotalsFromDom();
                scheduleCartQuantitySync(form);
            });
            input.addEventListener("change", () => {
                const id = form.querySelector('input[name="item_id"]')?.value;
                if (id && cartQtySyncTimers.has(id)) {
                    clearTimeout(cartQtySyncTimers.get(id));
                    cartQtySyncTimers.delete(id);
                }
                recalculateCartTotalsFromDom();
                syncCartQuantityForm(form);
            });
        }
    });
    cartTable.querySelectorAll(".cart-remove-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
            const itemId = btn.dataset.itemId;
            if (!itemId) {
                return;
            }
            const body = new FormData();
            body.append("item_id", itemId);
            try {
                const response = await fetch("/cart/remove", {
                    method: "POST",
                    body,
                    headers: { Accept: "application/json" },
                });
                if (!response.ok) {
                    return;
                }
                const data = await response.json();
                if (!data.ok) {
                    return;
                }
                btn.closest(".cart-row")?.remove();
                const countEl = document.querySelector("#cart-summary-count");
                const totalEl = document.querySelector("#cart-summary-total");
                if (countEl) {
                    countEl.textContent = String(data.count);
                }
                if (totalEl) {
                    totalEl.textContent = data.total;
                }
                if (data.count === 0) {
                    window.location.reload();
                }
            } catch {
                /* ignore */
            }
        });
    });
}
