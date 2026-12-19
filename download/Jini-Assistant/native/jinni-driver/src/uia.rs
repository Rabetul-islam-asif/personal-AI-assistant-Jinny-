//! MTA COM CUIAutomation element table builder + pattern executor with strict password subtree redaction.

use serde::{Deserialize, Serialize};
use windows::Win32::UI::Accessibility::{
    CUIAutomation, IUIAutomation, IUIAutomationCacheRequest, IUIAutomationElement, IUIAutomationExpandCollapsePattern,
    IUIAutomationInvokePattern, IUIAutomationLegacyIAccessiblePattern, IUIAutomationSelectionItemPattern,
    IUIAutomationTogglePattern, IUIAutomationValuePattern, TreeScope_Subtree, UIA_AutomationIdPropertyId,
    UIA_BoundingRectanglePropertyId, UIA_ClassNamePropertyId, UIA_ControlTypePropertyId, UIA_ExpandCollapsePatternId,
    UIA_HelpTextPropertyId, UIA_InvokePatternId, UIA_IsDialogPropertyId, UIA_IsEnabledPropertyId,
    UIA_IsPasswordPropertyId, UIA_LegacyIAccessiblePatternId, UIA_NamePropertyId, UIA_PROPERTY_ID,
    UIA_ProcessIdPropertyId, UIA_SelectionItemPatternId, UIA_TogglePatternId, UIA_ValuePatternId,
    UIA_WindowIsModalPropertyId,
};
use windows::Win32::System::Com::{CLSCTX_INPROC_SERVER, CoCreateInstance};
use windows::Win32::UI::WindowsAndMessaging::GetForegroundWindow;
use windows::core::BSTR;

use crate::probe;
use crate::winlist::{self, TargetBinding};

pub const MAX_NODES: usize = 3000;
pub const MAX_DEPTH: usize = 40;
pub const MAX_VALUE_CHARS: usize = 200;

mod control {
    pub const BUTTON: i32 = 50000;
    pub const CHECK_BOX: i32 = 50002;
    pub const COMBO_BOX: i32 = 50003;
    pub const EDIT: i32 = 50004;
    pub const HYPERLINK: i32 = 50005;
    pub const IMAGE: i32 = 50006;
    pub const LIST_ITEM: i32 = 50007;
    pub const MENU_ITEM: i32 = 50011;
    pub const RADIO_BUTTON: i32 = 50013;
    pub const SLIDER: i32 = 50015;
    pub const SPINNER: i32 = 50016;
    pub const TAB_ITEM: i32 = 50019;
    pub const TEXT: i32 = 50020;
    pub const TREE_ITEM: i32 = 50024;
    pub const DATA_ITEM: i32 = 50029;
    pub const DOCUMENT: i32 = 50030;
    pub const SPLIT_BUTTON: i32 = 50031;
    pub const WINDOW: i32 = 50032;
}

pub fn role_name(control_type: i32) -> &'static str {
    use control::*;
    match control_type {
        BUTTON | SPLIT_BUTTON => "button",
        EDIT => "field",
        DOCUMENT => "document",
        HYPERLINK => "link",
        TAB_ITEM => "tab",
        MENU_ITEM => "menuitem",
        DATA_ITEM => "cell",
        LIST_ITEM | TREE_ITEM => "row",
        CHECK_BOX => "checkbox",
        RADIO_BUTTON => "radio",
        COMBO_BOX => "combobox",
        SLIDER | SPINNER => "slider",
        TEXT => "text",
        IMAGE => "image",
        WINDOW => "window",
        _ => "group",
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AxElementJson {
    pub index: usize,
    pub role: String,
    pub name: String,
    pub bounds: [i32; 4], // [x, y, w, h]
    pub hwnd: isize,
    pub pid: u32,
    pub is_password: bool,
    pub in_dialog: bool,
    #[serde(default)]
    pub has_focus: bool,
    pub automation_id: String,
    pub value: String,
    pub enabled: bool,
    pub patterns: Vec<String>,
}

const UIA_PROP_HAS_KEYBOARD_FOCUS: i32 = 30008;
const UIA_PROP_IS_INVOKE_AVAIL: i32 = 30031;
const UIA_PROP_IS_EXPAND_AVAIL: i32 = 30028;
const UIA_PROP_IS_SELECTION_ITEM_AVAIL: i32 = 30036;
const UIA_PROP_IS_TOGGLE_AVAIL: i32 = 30041;
const UIA_PROP_IS_VALUE_AVAIL: i32 = 30043;
const UIA_PROP_IS_LEGACY_AVAIL: i32 = 30090;

struct StoredNode {
    element: IUIAutomationElement,
    is_password: bool,
    is_enabled: bool,
    hwnd: isize,
    pid: u32,
    role: String,
    name: String,
    automation_id: String,
    bounds: [i32; 4],
    in_dialog: bool,
    has_focus: bool,
    value: String,
    patterns: Vec<String>,
}

unsafe fn cached_bool(e: &IUIAutomationElement, id: i32) -> bool {
    unsafe { e.GetCachedPropertyValue(UIA_PROPERTY_ID(id)) }
        .ok()
        .and_then(|v| bool::try_from(&v).ok())
        .unwrap_or(false)
}

pub fn reads_value(control_type: i32, is_password: bool, under_password: bool) -> bool {
    !is_password && !under_password && matches!(control_type, control::EDIT | control::COMBO_BOX)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ShellScope {
    Taskbar,
    Desktop,
    Shell,
}

pub fn parse_shell_scope(target_app: Option<&str>) -> Option<ShellScope> {
    let raw = target_app?.trim();
    if raw.eq_ignore_ascii_case("@taskbar") {
        Some(ShellScope::Taskbar)
    } else if raw.eq_ignore_ascii_case("@desktop") {
        Some(ShellScope::Desktop)
    } else if raw.eq_ignore_ascii_case("@shell") {
        Some(ShellScope::Shell)
    } else {
        None
    }
}

pub fn clip_value(v: &str) -> String {
    v.chars().take(MAX_VALUE_CHARS).collect()
}

pub struct WinAx {
    uia: IUIAutomation,
    cache: IUIAutomationCacheRequest,
    nodes: Vec<StoredNode>,
}

impl WinAx {
    pub fn new() -> Result<Self, String> {
        unsafe {
            let uia: IUIAutomation = CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER)
                .map_err(|e| format!("uia: CUIAutomation: {e}"))?;
            let cache = uia
                .CreateCacheRequest()
                .map_err(|e| format!("uia: CreateCacheRequest: {e}"))?;
            let props = [
                UIA_BoundingRectanglePropertyId,
                UIA_ProcessIdPropertyId,
                UIA_ControlTypePropertyId,
                UIA_NamePropertyId,
                UIA_IsEnabledPropertyId,
                UIA_AutomationIdPropertyId,
                UIA_HelpTextPropertyId,
                UIA_IsPasswordPropertyId,
                UIA_ClassNamePropertyId,
                UIA_WindowIsModalPropertyId,
            ];
            for p in props {
                cache.AddProperty(p).map_err(|e| format!("uia: AddProperty: {e}"))?;
            }
            let _ = cache.AddProperty(UIA_IsDialogPropertyId);
            for pid in [
                UIA_PROP_HAS_KEYBOARD_FOCUS,
                UIA_PROP_IS_INVOKE_AVAIL,
                UIA_PROP_IS_EXPAND_AVAIL,
                UIA_PROP_IS_SELECTION_ITEM_AVAIL,
                UIA_PROP_IS_TOGGLE_AVAIL,
                UIA_PROP_IS_VALUE_AVAIL,
                UIA_PROP_IS_LEGACY_AVAIL,
            ] {
                let _ = cache.AddProperty(UIA_PROPERTY_ID(pid));
            }
            cache
                .SetTreeScope(TreeScope_Subtree)
                .map_err(|e| format!("uia: SetTreeScope: {e}"))?;
            let cond = uia
                .ControlViewCondition()
                .map_err(|e| format!("uia: ControlViewCondition: {e}"))?;
            cache
                .SetTreeFilter(&cond)
                .map_err(|e| format!("uia: SetTreeFilter: {e}"))?;
            Ok(Self {
                uia,
                cache,
                nodes: Vec::new(),
            })
        }
    }

    fn detect_cached_patterns(e: &IUIAutomationElement, sensitive: bool) -> Vec<String> {
        if sensitive {
            return Vec::new();
        }
        let mut out = Vec::with_capacity(4);
        unsafe {
            if cached_bool(e, UIA_PROP_IS_INVOKE_AVAIL) {
                out.push("invoke".into());
            }
            if cached_bool(e, UIA_PROP_IS_TOGGLE_AVAIL) {
                out.push("toggle".into());
            }
            if cached_bool(e, UIA_PROP_IS_SELECTION_ITEM_AVAIL) {
                out.push("select".into());
            }
            if cached_bool(e, UIA_PROP_IS_EXPAND_AVAIL) {
                out.push("expand".into());
            }
            if cached_bool(e, UIA_PROP_IS_VALUE_AVAIL) {
                out.push("value".into());
            }
            if cached_bool(e, UIA_PROP_IS_LEGACY_AVAIL) {
                out.push("default_action".into());
            }
        }
        out
    }

    fn collect_node(
        &mut self,
        e: &IUIAutomationElement,
        root_hwnd: isize,
        under_password: bool,
        in_dialog_ctx: bool,
        depth: usize,
    ) {
        if self.nodes.len() >= MAX_NODES || depth > MAX_DEPTH {
            return;
        }
        unsafe {
            let ct = e.CachedControlType().map(|c| c.0).unwrap_or(0);
            // Unknown IsPassword fails closed as secret!
            let is_pw = e.CachedIsPassword().map(|b| b.as_bool()).unwrap_or(true);
            let sensitive = is_pw || under_password;
            let cls = e.CachedClassName().map(|s| s.to_string()).unwrap_or_default();
            let modal = cached_bool(e, UIA_WindowIsModalPropertyId.0);
            let dialog = cached_bool(e, UIA_IsDialogPropertyId.0) || modal || (ct == control::WINDOW && cls == "#32770");
            let next_dialog = in_dialog_ctx || dialog;
            let has_focus = cached_bool(e, UIA_PROP_HAS_KEYBOARD_FOCUS);
            let r = e.CachedBoundingRectangle().unwrap_or_default();
            let w = (r.right - r.left).max(0) as i32;
            let h = (r.bottom - r.top).max(0) as i32;
            let enabled = e.CachedIsEnabled().map(|b| b.as_bool()).unwrap_or(true);
            let pid = e.CachedProcessId().unwrap_or(0) as u32;

            let name = if sensitive {
                String::new()
            } else {
                e.CachedName().map(|s| s.to_string()).unwrap_or_default()
            };
            let aid = if sensitive {
                String::new()
            } else {
                e.CachedAutomationId().map(|s| s.to_string()).unwrap_or_default()
            };
            let has_value = !sensitive && cached_bool(e, UIA_PROP_IS_VALUE_AVAIL);
            let val = if has_value
                && reads_value(ct, is_pw, under_password)
                && let Ok(vp) = e.GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
                && let Ok(v) = vp.CurrentValue()
            {
                clip_value(&v.to_string())
            } else {
                String::new()
            };

            let role = role_name(ct).to_string();
            let keep = role != "group" || !name.is_empty() || !aid.is_empty() || sensitive;
            if keep && (w > 0 || h > 0 || sensitive) {
                let patterns = Self::detect_cached_patterns(e, sensitive);
                self.nodes.push(StoredNode {
                    element: e.clone(),
                    is_password: sensitive,
                    is_enabled: enabled,
                    hwnd: root_hwnd,
                    pid,
                    role,
                    name,
                    automation_id: aid,
                    bounds: [r.left as i32, r.top as i32, w, h],
                    in_dialog: next_dialog,
                    has_focus,
                    value: val,
                    patterns,
                });
            }

            if depth < MAX_DEPTH
                && self.nodes.len() < MAX_NODES
                && let Ok(children) = e.GetCachedChildren()
            {
                let n = children.Length().unwrap_or(0);
                for i in 0..n {
                    if self.nodes.len() >= MAX_NODES {
                        break;
                    }
                    if let Ok(child) = children.GetElement(i) {
                        self.collect_node(&child, root_hwnd, sensitive, next_dialog, depth + 1);
                    }
                }
            }
        }
    }

    pub fn refresh(&mut self, target_app: Option<&str>) -> Result<(String, u32, Vec<AxElementJson>), String> {
        let _dpi = probe::DpiGuard::per_monitor_v2();
        self.nodes.clear();

        let (roots, active_title, active_pid): (Vec<isize>, String, u32) =
            if let Some(scope) = parse_shell_scope(target_app) {
                let (inc_tb, inc_dt, label) = match scope {
                    ShellScope::Taskbar => (true, false, "@taskbar"),
                    ShellScope::Desktop => (false, true, "@desktop"),
                    ShellScope::Shell => (true, true, "@shell"),
                };
                let found = probe::shell_roots(inc_tb, inc_dt);
                let first_pid = found.first().map(|(_, p)| *p).unwrap_or(0);
                let hwnds = found.into_iter().map(|(h, _)| h).collect();
                (hwnds, label.to_string(), first_pid)
            } else if let Some(name) = target_app.map(str::trim).filter(|s| !s.is_empty()) {
            let binding: TargetBinding = probe::find_target(name)?;
            let wins = probe::raw_windows();
            let start_fn = probe::memo_start_time();
            let order = winlist::paint_order(&wins, binding, &start_fn);
            let classes: Vec<(isize, String)> = order
                .into_iter()
                .rev()
                .map(|(h, _)| (h, probe::class_name(probe::hwnd_from(h))))
                .collect();
            let refs: Vec<(isize, &str)> = classes.iter().map(|(h, c)| (*h, c.as_str())).collect();
            let ax_list: Vec<isize> = winlist::ax_windows(&refs)
                .into_iter()
                .filter_map(|h| {
                    let (pid, root) = probe::owner_of(probe::hwnd_from(h));
                    (pid == binding.pid).then_some(root)
                })
                .collect();
            let first_title = ax_list
                .first()
                .map(|h| probe::title_of(probe::hwnd_from(*h)))
                .unwrap_or_default();
            (ax_list, first_title, binding.pid)
        } else {
            let fg = unsafe { GetForegroundWindow() };
            if fg.0.is_null() {
                return Ok((String::new(), 0, Vec::new()));
            }
            let (pid, root) = probe::owner_of(fg);
            let mut title = probe::title_of(fg);
            if title.is_empty() && root != fg.0 as isize {
                title = probe::title_of(probe::hwnd_from(root));
            }
            (vec![root], title, pid)
        };

        for root_hwnd in roots {
            if self.nodes.len() >= MAX_NODES {
                break;
            }
            if let Ok(root_el) = unsafe { self.uia.ElementFromHandleBuildCache(probe::hwnd_from(root_hwnd), &self.cache) } {
                self.collect_node(&root_el, root_hwnd, false, false, 0);
            }
        }

        let elements = self
            .nodes
            .iter()
            .enumerate()
            .map(|(i, n)| AxElementJson {
                index: i + 1,
                role: n.role.clone(),
                name: n.name.clone(),
                bounds: n.bounds,
                hwnd: n.hwnd,
                pid: n.pid,
                is_password: n.is_password,
                in_dialog: n.in_dialog,
                has_focus: n.has_focus,
                automation_id: n.automation_id.clone(),
                value: n.value.clone(),
                enabled: n.is_enabled,
                patterns: n.patterns.clone(),
            })
            .collect();

        Ok((active_title, active_pid, elements))
    }

    pub fn node_hwnd_state(&self, index_1based: usize) -> Option<(isize, bool, bool)> {
        self.nodes
            .get(index_1based.saturating_sub(1))
            .map(|n| (n.hwnd, n.is_password, n.is_enabled))
    }

    pub fn node_bounds(&self, index_1based: usize) -> Option<([i32; 4], bool)> {
        self.nodes
            .get(index_1based.saturating_sub(1))
            .map(|n| (n.bounds, n.is_password))
    }

    pub fn el_focus(&self, index_1based: usize) -> Result<&'static str, &'static str> {
        let node = self
            .nodes
            .get(index_1based.saturating_sub(1))
            .ok_or("stale_target")?;
        if node.is_password {
            return Err("password_protected");
        }
        if !node.is_enabled {
            return Err("element_disabled");
        }
        unsafe { node.element.SetFocus() }.map_err(|_| "stale_target")?;
        Ok("ax-focus")
    }

    pub fn el_press(&self, index_1based: usize, background: bool) -> Result<&'static str, &'static str> {
        let node = self
            .nodes
            .get(index_1based.saturating_sub(1))
            .ok_or("stale_target")?;
        if node.is_password {
            return Err("password_protected");
        }
        if !node.is_enabled {
            return Err("element_disabled");
        }
        unsafe {
            if let Ok(p) = node.element.GetCurrentPatternAs::<IUIAutomationInvokePattern>(UIA_InvokePatternId)
                && p.Invoke().is_ok()
            {
                return Ok("ax-invoke");
            }
            if let Ok(p) = node.element.GetCurrentPatternAs::<IUIAutomationTogglePattern>(UIA_TogglePatternId)
                && p.Toggle().is_ok()
            {
                return Ok("ax-toggle");
            }
            if let Ok(p) = node.element.GetCurrentPatternAs::<IUIAutomationSelectionItemPattern>(UIA_SelectionItemPatternId)
                && p.Select().is_ok()
            {
                return Ok("ax-select");
            }
            if let Ok(p) = node.element.GetCurrentPatternAs::<IUIAutomationExpandCollapsePattern>(UIA_ExpandCollapsePatternId)
                && p.Expand().is_ok()
            {
                return Ok("ax-expand");
            }
            if let Ok(p) = node.element.GetCurrentPatternAs::<IUIAutomationLegacyIAccessiblePattern>(UIA_LegacyIAccessiblePatternId)
                && p.DoDefaultAction().is_ok()
            {
                return Ok("ax-legacy");
            }
            if !background && node.element.SetFocus().is_ok() {
                return Ok("ax-focus");
            }
        }
        Err("bad_command")
    }

    pub fn el_type(&self, index_1based: usize, text: &str, replace: bool) -> Result<&'static str, &'static str> {
        let node = self
            .nodes
            .get(index_1based.saturating_sub(1))
            .ok_or("stale_target")?;
        if node.is_password {
            return Err("password_protected");
        }
        if !node.is_enabled {
            return Err("element_disabled");
        }
        unsafe {
            let vp = node
                .element
                .GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
                .map_err(|_| "bad_command")?;
            if vp.CurrentIsReadOnly().map(|b| b.as_bool()).unwrap_or(true) {
                return Err("element_disabled");
            }
            let next_val = if replace {
                text.to_string()
            } else {
                let cur = vp.CurrentValue().map(|b| b.to_string()).unwrap_or_default();
                format!("{cur}{text}")
            };
            vp.SetValue(&BSTR::from(next_val.as_str()))
                .map_err(|_| "bad_command")?;
            Ok("ax-value")
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn password_and_nested_children_never_expose_values() {
        assert!(!reads_value(control::EDIT, true, false));
        assert!(!reads_value(control::EDIT, false, true));
        assert!(reads_value(control::EDIT, false, false));
        assert!(!reads_value(control::BUTTON, false, false));
    }

    #[test]
    fn shell_scope_sentinels_parse_case_insensitively() {
        assert_eq!(parse_shell_scope(Some("@taskbar")), Some(ShellScope::Taskbar));
        assert_eq!(parse_shell_scope(Some("  @TaskBar  ")), Some(ShellScope::Taskbar));
        assert_eq!(parse_shell_scope(Some("@desktop")), Some(ShellScope::Desktop));
        assert_eq!(parse_shell_scope(Some("@SHELL")), Some(ShellScope::Shell));
        assert_eq!(parse_shell_scope(Some("chrome")), None);
        assert_eq!(parse_shell_scope(Some("taskbar")), None);
        assert_eq!(parse_shell_scope(Some("")), None);
        assert_eq!(parse_shell_scope(None), None);
    }
}
