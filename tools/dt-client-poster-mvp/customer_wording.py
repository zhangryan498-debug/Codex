"""Customer wording for text the workbench writes itself.

A customer workspace (customer_models is not None, the switch F123 uses for the page) gets tool labels, descriptions,
error messages, field labels and the app-authored lines of reports and receipts without internal role wording. Only
literals the application owns pass through say(), before any customer value is inserted, so customer-submitted text
is never reworded. Reports are written once with the wording of the workspace that creates them; the stored file,
the page, the download and every hash are computed over the same bytes. A preview workspace keeps the original text.
"""

from pathlib import Path

APP = Path(__file__).resolve().parent

# (source files, original phrase, customer phrase). Order matters: a longer phrase comes before any phrase it
# contains. Each original phrase must still appear in each listed source file.
EDITS = (
    (("workflow_lead_delivery.py",), "负责人：接收经营证据（本机测试）", "负责人：接收经营证据（本机）"),
    (("workflow_shoot_handoff.py",), "现场测试岗｜领取拍摄清单", "现场岗｜领取拍摄清单"),
    (("workflow_shoot_handoff.py",), "现场测试岗｜按镜号回交", "现场岗｜按镜号回交"),
    (("workflow_shoot_handoff.py",), "当前测试岗位须匹配", "当前岗位须匹配"),
    (("role_tools_extra.py",), "按 D&T 内部测试口径", "按 D&T 内部口径"),
    (("workflow_live_offline.py",), "需替换成真实测试回执", "需替换成真实回执"),
    (("workflow_poster_delivery.py",), "商城测试岗领取", "商城岗领取"),
    (("workflow_poster_delivery.py",), "测试收件岗位", "收件岗位"),
    (("workflow_poster_delivery.py",), "未在本次打包测试复测", "未在本次打包时复测"),
    (("workflow_ph_competitor_cod.py",), "核对独立测试角色", "核对独立角色"),
    (("workflow_competitor_compare_readiness.py",), "竞品分析测试角色", "竞品分析角色"),
    (("workflow_ph_competitor_cod.py",), "竞品测试角色", "竞品角色"),
    (("workflow_ph_stock_readback.py",), "商城测试收件角色", "商城收件角色"),
    (("workflow_ph_competitor_cod.py", "workflow_ph_stock_readback.py"), "商城测试角色", "商城角色"),
    (("workflow_ad_lead_plan.py",), "负责人测试角色", "负责人角色"),
    (("workflow_teardown_report.py",), "本机测试角色回执", "本机角色回执"),
    (("workflow_ad_channel_intake.py", "workflow_ph_cert_intake.py"), "投放测试岗位", "投放岗位"),
    (("workflow_ad_channel_intake.py",), "收件测试身份", "收件身份"),
    (("workflow_ph_cert_intake.py",), "投放测试身份", "投放身份"),
    (("workflow_ad_creative_custody.py",), "同站测试岗位", "同站岗位"),
    (("workflow_shop_stock_handoff.py",), "测试岗位身份", "岗位身份"),
    (("workflow_shop_stock_handoff.py",), "测试岗位 ", "岗位 "),
    (("workflow_shop_stock_handoff.py",), "合成离线测试。", "合成离线流程。"),
    (("workflow_ad_mode_readback.py", "workflow_cn_sales_plans.py"), "测试收件人", "收件人"),
    (("workflow_cn_sales_plans.py",), "不在测试词库", "不在可用词库"),
    (("workflow_live_team.py",), "姓名或测试编号", "姓名或编号"),
    (("workflow_lead_environment.py",), "测试金额", "金额"),
    (("workflow_offline_review.py",), "冻结测试的七日窗", "冻结口径的七日窗"),
    (("workflow_competitor.py",), " · 合成测试", " · 合成样本"),
    (("workflow_teardown.py", "workflow_teardown_report.py"), "合成测试素材", "合成素材"),
)

_customer = None


def edits():
    """The (original, customer) pairs, after checking each original phrase is still in its source files."""
    for files, old, _ in EDITS:
        for name in files:
            if old not in (APP / name).read_text(encoding="utf-8"):
                raise ValueError("Customer wording no longer matches " + name + ".")
    return tuple((old, new) for _, old, new in EDITS)


def use(customer):
    """Selects the wording once per process: True for a customer workspace, False for preview."""
    global _customer
    customer = bool(customer)
    if _customer is not None and _customer != customer:
        raise ValueError("This process already serves the other workspace kind.")
    if customer:
        edits()
    _customer = customer


def say(text):
    """An application-owned literal in the current workspace's wording. Never pass customer values."""
    if not _customer:
        return text
    for _, old, new in EDITS:
        text = text.replace(old, new)
    return text
