let briefingDefaults = {};
let savedContentDefaults = {};
window.onload = function()
{
    DtcFields.attach(window, dtcFieldPayload);
    PopupBriefing.attach(window, dtcFieldPayload.popup_scope);
    bindClipboardImagePasteHandlers();
    try { savedContentDefaults = JSON.parse(localStorage.getItem("contenteditablesDef") || "{}"); }
    catch { savedContentDefaults = {}; }
    saveContenteditablesDefaults();

    // Cached LOS can finish immediately; restore it only after the stores and
    // generated defaults are ready for its change callback to save state.
    if (typeof map !== "undefined") {
        try { restoreMapView(JSON.parse(localStorage.getItem("contenteditables") || "{}")); }
        catch (error) { console.error(error); }
    }

    const restore = localStorage.getItem("onrefresh");
    if (restore === "restore") loadChangedData();
    if (restore === "reset") saveChangedData();
    localStorage.setItem("onrefresh", "");
};

function collectRefreshDraft() {
    const fields = {};
    document.querySelectorAll('[contenteditable="true"], [data-persistent-field="true"]').forEach((el) => {
        if (el.id && !el.hasAttribute("data-dtc-field")) fields[el.id] = serializeEditableContent(el);
    });
    const view = {};
    document.querySelectorAll('.hidable').forEach((el) => { view[el.id + '_display'] = el.style.display; });
    if (typeof map !== "undefined") {
        view.mapBaseMode = typeof MAP_BASE_MODE !== "undefined" ? MAP_BASE_MODE : "local_tiles";
        view.mapCenter = map.getCenter();
        view.mapZoom = map.getZoom();
        // A generated bullseye must follow the new mission unless it was edited.
        const bullseye = bullseye_overlay.getCenter();
        if (!DraftState.equal(bullseye, briefingDefaults.bullseyePos)) view.bullseyePos = bullseye;
    }
    if (window.briefingMapAnnotations) view.__map_annotations = window.briefingMapAnnotations.snapshot();
    if (window.briefingMapUnits) view.__map_units = window.briefingMapUnits.snapshot();
    if (window.briefingMapLOS) view.__map_los = window.briefingMapLOS.snapshot();
    return { scope: dtcFieldPayload.scope, baseline: briefingDefaults, fields, view };
}

function restoreRefreshDraft(draft) {
    if (!draft || draft.scope !== dtcFieldPayload.scope) return false;
    const fields = DraftState.rebase(draft.baseline, draft.fields, briefingDefaults);
    document.querySelectorAll('[contenteditable="true"], [data-persistent-field="true"]').forEach((el) => {
        if (!el.hasAttribute("data-dtc-field") && Object.hasOwn(fields, el.id)) el.innerHTML = fields[el.id];
    });
    loadContenteditables(draft.view);
    restoreMapView(draft.view);
    return true;
}

function getPersistentContenteditableElements() {
    return Array.from(document.querySelectorAll('[contenteditable="true"], [data-persistent-field="true"]'))
        .filter((el) => el.dataset.localStorage !== "ignore" && !el.hasAttribute("data-dtc-field"));
}

function insertNodeAtCursor(node, fallbackContainer) {
    const selection = window.getSelection();
    if (!selection || selection.rangeCount === 0 || !fallbackContainer.contains(selection.anchorNode)) {
        fallbackContainer.appendChild(node);
        return;
    }
    const range = selection.getRangeAt(0);
    range.deleteContents();
    range.insertNode(node);
    range.setStartAfter(node);
    range.setEndAfter(node);
    selection.removeAllRanges();
    selection.addRange(range);
}

function bindClipboardImagePasteHandlers() {
    const contenteditableElements = document.querySelectorAll('[contenteditable="true"]:not([data-dtc-field])');
    contenteditableElements.forEach((el) => {
        if (el.dataset.imagePasteBound === "1") {
            return;
        }
        el.dataset.imagePasteBound = "1";
        el.addEventListener("paste", (event) => {
            const items = Array.from((event.clipboardData && event.clipboardData.items) || []);
            const imageItems = items.filter((item) => item.kind === "file" && item.type.startsWith("image/"));
            if (!imageItems.length) {
                return;
            }
            event.preventDefault();
            imageItems.forEach((item) => {
                const file = item.getAsFile();
                if (!file) {
                    return;
                }
                const reader = new FileReader();
                reader.onload = function () {
                    const img = document.createElement("img");
                    img.src = reader.result;
                    img.style.maxWidth = "100%";
                    img.style.height = "auto";
                    insertNodeAtCursor(img, el);
                    saveChangedData();
                };
                reader.readAsDataURL(file);
            });
        });
    });
}

function serializeEditableContent(el) {
    if (!el) {
        return "";
    }
    const clone = el.cloneNode(true);
    const sourceImages = el.querySelectorAll("img");
    const clonedImages = clone.querySelectorAll("img");
    for (let i = 0; i < clonedImages.length; i++) {
        const cloneImg = clonedImages[i];
        const src = cloneImg.getAttribute("src") || "";
        if (!src || src.startsWith("data:")) {
            continue;
        }
        const sourceImg = sourceImages[i];
        if (!sourceImg) {
            continue;
        }
        try {
            const width = sourceImg.naturalWidth || sourceImg.width || 0;
            const height = sourceImg.naturalHeight || sourceImg.height || 0;
            if (!width || !height) {
                continue;
            }
            const canvas = document.createElement("canvas");
            canvas.width = width;
            canvas.height = height;
            const ctx = canvas.getContext("2d");
            ctx.drawImage(sourceImg, 0, 0, width, height);
            cloneImg.setAttribute("src", canvas.toDataURL("image/png"));
        }
        catch (error) {
            console.error("Failed to serialize pasted image", error);
        }
    }
    return clone.innerHTML;
}

function collectChangedData() {
    const contenteditableElements = getPersistentContenteditableElements();
    const contentData = {
        __dtc_fields: window.dtcFieldStore.snapshot(),
        __popup_plan: window.popupBriefingStore.snapshot(),
        __defaults: briefingDefaults,
    };
    if (window.briefingMapAnnotations) contentData.__map_annotations = window.briefingMapAnnotations.snapshot();
    if (window.briefingMapUnits) contentData.__map_units = window.briefingMapUnits.snapshot();
    if (window.briefingMapLOS) contentData.__map_los = window.briefingMapLOS.snapshot();
    contenteditableElements.forEach(el => {
        const key = el.id;
        contentData[key] = serializeEditableContent(el);
    });
    const hidableElements = document.querySelectorAll('.hidable');
    hidableElements.forEach(el => {
	const key = el.id + '_display';
	contentData[key] = el.style.display;
    });

    if (typeof map != 'undefined') {
	contentData["mapBaseMode"] = typeof MAP_BASE_MODE != 'undefined' ? MAP_BASE_MODE : "local_tiles";
	contentData["mapZoom"] = map.getZoom();
	contentData["mapCenter"] = map.getCenter();
	contentData['bullseyePos'] = bullseye_overlay.getCenter();
    }
    var selected_files = document.getElementsByClassName('imageFileInput');
    for (i = 0; i < selected_files.length; i++) {
	try {
	    contentData[selected_files[i].id] = selected_files[i].files[0].name;
	}
	catch (error) {
	    console.error(error);
	}

    }
    return contentData;
}

function saveChangedData() {
    let retained = {};
    try { retained = JSON.parse(localStorage.getItem('contenteditables') || '{}'); }
    catch { /* Replace malformed storage with the current snapshot. */ }
    const contentData = { ...retained, ...collectChangedData() };
    if (Object.keys(briefingDefaults).length) contentData.__defaults = { ...retained.__defaults, ...briefingDefaults };
    window.dtcFieldStore.save();
    localStorage.setItem('contenteditables', JSON.stringify(contentData));
    return contentData;
}

function saveContenteditablesDefaults() {
    const contenteditableElements = getPersistentContenteditableElements();
    const contentDataDef = {};
    contenteditableElements.forEach(el => {
        const key = el.id;
        contentDataDef[key] = el.innerHTML;
    });
    try {
	contentDataDef["mapInput"] = "map.png";
	contentDataDef["mapBaseMode"] = typeof MAP_BASE_MODE != 'undefined' ? MAP_BASE_MODE : "local_tiles";
	contentDataDef["mapZoom"] = map.getZoom();
	contentDataDef["mapCenter"] = map.getCenter();
	contentDataDef['bullseyePos'] = bullseye_overlay.getCenter();
    }
    catch (error) {
	console.error(error);
    }
    localStorage.setItem('contenteditablesDef', JSON.stringify(contentDataDef));
    briefingDefaults = { ...contentDataDef };
    document.querySelectorAll('[contenteditable="true"][data-local-storage="ignore"][id]').forEach((el) => {
        briefingDefaults[el.id] = el.innerHTML;
    });
}

function loadChangedData() {
    loadContenteditables();
    loadImages();
}

function restoreDefaultAtId(id) {
    const toRestore = document.querySelectorAll("." + id);
    const contentDataDef = JSON.parse(localStorage.getItem('contenteditablesDef') || '{}');
    for (i = 0; i < toRestore.length; i ++) {
	toRestore[i].innerHTML = contentDataDef[toRestore[i].id];
    }
}

function loadImages() {
    const contentData = JSON.parse(localStorage.getItem('contenteditables') || '{}');

    if (contentData["mapInput"] !== "" && typeof contentData["mapInput"] !== 'undefined') {
	drawMap("assets/maps/" + contentData["mapInput"]);
    }
    restoreMapView(contentData);

    const refCellMappings = [
        { cellId: "tgt1Ref", legacySrcKey: "tgt1Img_src", legacyInputKey: "tgt1Input" },
        { cellId: "tgt2Ref", legacySrcKey: "tgt2Img_src", legacyInputKey: "tgt2Input" },
        { cellId: "tgt3Ref", legacySrcKey: "tgt3Img_src", legacyInputKey: "tgt3Input" },
    ];
    refCellMappings.forEach(({ cellId, legacySrcKey, legacyInputKey }) => {
        const cell = document.getElementById(cellId);
        if (!cell || (cell.innerHTML && cell.innerHTML.trim() !== "")) {
            return;
        }
        if (contentData[legacySrcKey]) {
            cell.innerHTML = '<img src="' + contentData[legacySrcKey] + '" alt="" style="max-width: 100%; height: auto; width: auto; display: block; margin: 0 auto;">';
            return;
        }
        if (typeof contentData[legacyInputKey] !== 'undefined' && contentData[legacyInputKey] !== "") {
            cell.innerHTML = '<img src="assets/targets/' + contentData[legacyInputKey] + '" alt="" style="max-width: 100%; height: auto; width: auto; display: block; margin: 0 auto;">';
        }
    });

}

function restoreMapView(contentData) {
    window.briefingMapAnnotations?.restore(contentData.__map_annotations);
    window.briefingMapUnits?.restore(contentData.__map_units);
    window.briefingMapLOS?.restore(contentData.__map_los);
    try {
	const currentMapBaseMode = typeof MAP_BASE_MODE != 'undefined' ? MAP_BASE_MODE : "local_tiles";
	const savedMapBaseMode = contentData["mapBaseMode"];
	const mapCenter = contentData["mapCenter"];
	const mapZoom = Number(contentData["mapZoom"]);
	const bullseyePos = contentData["bullseyePos"];
	const hasValidLatLng = (value) => value && Number.isFinite(Number(value.lat)) && Number.isFinite(Number(value.lng));
	if (savedMapBaseMode === currentMapBaseMode) {
	    if (hasValidLatLng(mapCenter) && Number.isFinite(mapZoom)) {
		map.setView(mapCenter, mapZoom);
	    }
	    if (hasValidLatLng(bullseyePos)) {
		setBullseye(bullseyePos);
	    }
	}
    }
    catch (error) {
	console.error(error);
    }
}

function loadContenteditables(data = null) {
    const contentData = data || JSON.parse(localStorage.getItem('contenteditables') || '{}');
    const defaults = contentData.__defaults || savedContentDefaults;
    Object.keys(contentData).forEach(key => {
        const el = document.getElementById(key);
        if (el && el.dataset.localStorage !== "ignore" && !el.hasAttribute("data-dtc-field")) {
            el.innerHTML = !data && contentData[key] === defaults[key] && Object.hasOwn(briefingDefaults, key)
                ? briefingDefaults[key] : contentData[key];
	}
        if (key.split("_").at(-1) == "display") {
	    const el_display = document.getElementById(key.slice(0, -8));
            if (el_display) {
		el_display.style.display = contentData[key];
		try {
		    const el_arrow = document.getElementById(key.slice(0, -8) + "_header").querySelector(".arrow");
		    el_arrow.innerHTML = (contentData[key] == "none") ? "▸" : "▼";
		}
		catch (error) {
		    console.error(error);
		    console.log(key);
		}
            }
	}});
}

function reloadFromFiles() {
    localStorage.setItem("onrefresh", "restore");
    window.location.reload();
    return "false";
}

async function resetContenteditables() {
    if (await window.InterfaceUI.confirm({ title: "Reset", message: "Are you sure? This will overwrite all changes." })) {
        window.dtcFieldStore.reset();
        localStorage.removeItem('contenteditables');
        localStorage.setItem("onrefresh", "reset");
	var selected_files = document.getElementsByClassName('imageFileInput');
	for (i = 0; i < selected_files.length; i++) {
	    try {
		selected_files[i].value = "";
	    }
	    catch (error) {
		console.error(error);
	    }}
	window.location.reload();
        return "false";
    }
}
function toggleVis(chkbox) {
    var element_id = chkbox.id.split("_")[0];
    var element = document.getElementById(element_id).style.display = chkbox.checked ? "" : "none";
}

function toggleVisHeader(header) {
    var element_id = header.id.replace(/_header$/, "");
    var element = document.getElementById(element_id);
    var element_arrow = header.querySelector(".arrow");
    if (element.style.display == "none") {
	element.style.display = "";
	element_arrow.innerHTML = "▼";
    }
    else {
	element.style.display = "none";
	element_arrow.innerHTML = "▸";
    }
}
