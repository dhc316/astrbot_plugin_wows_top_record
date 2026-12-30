"""Editorial Porcelain & Brass card renderers with WG official warship artwork."""
from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import TYPE_CHECKING

from PIL import ImageDraw

from . import canvas, theme

if TYPE_CHECKING:
    from ..core.models import RecordsReport, ShipRecordRow


def _fmt_value(value: int, suffix: str) -> str:
    return f"{value:,}{suffix}"


def _ship_name_color(row: ShipRecordRow) -> tuple[int, int, int]:
    """Premium and special ships render in pure brushed gold (no star prefix)."""
    if row.is_premium or row.is_special:
        return theme.TEXT_PREMIUM_GOLD
    return theme.TEXT_INK


def _tier_text(tier: int | None) -> str:
    if tier is None:
        return ""
    if tier >= 11:
        return "超战"
    return f"T{tier} {theme.TIER_LABELS.get(tier, '')}".strip()


def _meta_parts(row: ShipRecordRow) -> tuple[str, tuple[int, int, int]]:
    """Build clean editorial metadata caption & ship-class dot color."""
    pieces: list[str] = []
    t_txt = _tier_text(row.tier)
    if t_txt:
        pieces.append(t_txt)
    type_cn, type_col = theme.SHIP_TYPE_STYLE.get(
        row.ship_type or "",
        (row.ship_type or "", theme.TEXT_MUTED),
    )
    if type_cn:
        pieces.append(type_cn)
    if row.nation:
        pieces.append(theme.NATION_CN.get(row.nation, row.nation.upper()))
    return " · ".join(pieces) if pieces else "战舰", type_col


def render_records_card(report: RecordsReport) -> bytes:
    """Render a Porcelain & Brass Maritime Showcase card (Top-3 Podium + Data Table)."""
    rows = report.rows
    podium_rows = rows[:3]
    table_rows = rows[3:]

    w = theme.CARD_WIDTH
    pad = theme.OUTER_PAD

    y_kpi = theme.MASTHEAD_H
    y_podium = y_kpi + theme.KPI_BAND_H + 26
    y_after_podium = y_podium + (theme.PODIUM_H if podium_rows else 0)

    table_block_h = 0
    if table_rows:
        table_block_h = 24 + theme.TABLE_HEADER_H + len(table_rows) * theme.TABLE_ROW_H + 8

    total_h = y_after_podium + table_block_h + theme.FOOTER_H + 20

    img = canvas.build_editorial_canvas(w, total_h)
    draw = ImageDraw.Draw(img, "RGBA")

    f_eyebrow = theme.load_font(15, bold=True)
    f_title = theme.load_font(44, bold=True)
    f_top_badge = theme.load_font(20, bold=True)
    f_sub = theme.load_font(18, bold=False)
    f_cmd_tag = theme.load_font(15, bold=True)
    f_cmd_name = theme.load_font(30, bold=True)
    f_cmd_id = theme.load_font(16, bold=False)

    f_kpi_lbl = theme.load_font(16, bold=False)
    f_kpi_val = theme.load_font(28, bold=True)

    f_pod_rank = theme.load_font(22, bold=True)
    f_pod_meta = theme.load_font(16, bold=False)
    f_pod_ship = theme.load_font(26, bold=True)
    f_pod_val = theme.load_font(34, bold=True)
    f_pod_bt = theme.load_font(16, bold=False)

    f_th = theme.load_font(15, bold=True)
    f_tr_rank = theme.load_font(20, bold=True)
    f_tr_ship = theme.load_font(22, bold=True)
    f_tr_meta = theme.load_font(16, bold=False)
    f_tr_val = theme.load_font(25, bold=True)
    f_tr_bt = theme.load_font(17, bold=False)
    f_tr_pct = theme.load_font(15, bold=True)
    f_foot = theme.load_font(16, bold=False)

    # ---------------- Masthead Banner ----------------
    draw.text(
        (pad, 24),
        "WORLD OF WARSHIPS  ·  WARSHIP RECORD ARCHIVE",
        font=f_eyebrow,
        fill=theme.BRASS_RULE,
    )
    title_str = f"{report.metric.cn_label}榜"
    draw.text((pad, 48), title_str, font=f_title, fill=theme.TEXT_LIGHT)
    tw, _ = canvas.measure_text(draw, title_str, f_title)

    # Crisp brass-outlined TOP N pill next to title
    pill_x = pad + tw + 18
    pill_txt = f"TOP {report.top_n}"
    ptw, pth = canvas.measure_text(draw, pill_txt, f_top_badge)
    draw.rounded_rectangle(
        [pill_x, 62, pill_x + ptw + 26, 62 + 34],
        radius=17,
        fill=(202, 154, 58, 38),
        outline=theme.BRASS_RULE,
        width=1,
    )
    draw.text((pill_x + 13, 66), pill_txt, font=f_top_badge, fill=(247, 214, 134))

    if report.metric.value == "xp":
        if report.xp_mode == "base_165":
            sub_text = "随机战单船历史最高纪录 · 经验已按战舰高账 ÷1.65 换算为基础经验"
        else:
            sub_text = "随机战单船历史最高纪录 · 经验为官方 API 原始值（含当时高账加成）"
    else:
        sub_text = "随机战单船历史最高纪录 · 每艘战舰至多收录其历史最佳一场"
    draw.text((pad, 108), sub_text, font=f_sub, fill=theme.TEXT_LIGHT_SUB)

    # Right Commander Nameplate inside Masthead (auto-fit long nicknames cleanly)
    plate_w = 400
    plate_x0 = w - pad - plate_w
    draw.rounded_rectangle(
        [plate_x0, 24, w - pad, 124],
        radius=12,
        fill=(255, 255, 255, 16),
        outline=(255, 255, 255, 42),
        width=1,
    )
    reg_label = f"{report.region.cn_name}  ·  {report.region.value.upper()}"
    draw.text((plate_x0 + 20, 34), reg_label, font=f_cmd_tag, fill=theme.BRASS_RULE)
    name_max_w = plate_w - 40
    chosen_font = f_cmd_name
    for sz in (30, 26, 23):
        cand = theme.load_font(sz, bold=True)
        if canvas.measure_text(draw, report.nickname, cand)[0] <= name_max_w:
            chosen_font = cand
            break
    else:
        chosen_font = theme.load_font(23, bold=True)
    fitted_nick = canvas.truncate_text(draw, report.nickname, chosen_font, name_max_w)
    draw.text((plate_x0 + 20, 58), fitted_nick, font=chosen_font, fill=theme.TEXT_LIGHT)
    draw.text((plate_x0 + 20, 96), f"ID {report.account_id}", font=f_cmd_id, fill=theme.TEXT_LIGHT_SUB)

    # ---------------- Integrated Crisp White KPI Band ----------------
    draw.rectangle([0, y_kpi, w, y_kpi + theme.KPI_BAND_H], fill=theme.SURFACE_WHITE)
    draw.line([(0, y_kpi + theme.KPI_BAND_H), (w, y_kpi + theme.KPI_BAND_H)], fill=theme.BORDER_CARD, width=1)

    best_str = (
        _fmt_value(report.account_best, report.metric.unit_suffix)
        if report.account_best is not None
        else "—"
    )
    kpis = [
        ("随机战总场次", f"{report.battles:,}", theme.TEXT_INK),
        ("综合胜率", f"{report.win_rate:.2f}%", theme.win_rate_color(report.win_rate)),
        ("有战绩战舰", f"{report.total_ships:,} 艘", (24, 102, 162)),
        ("账号单场最高", best_str, theme.TEXT_PREMIUM_GOLD),
    ]
    col_w = (w - pad * 2) // 4
    for idx, (lbl, val, col) in enumerate(kpis):
        cx0 = pad + idx * col_w
        if idx > 0:
            draw.line([(cx0, y_kpi + 18), (cx0, y_kpi + theme.KPI_BAND_H - 18)], fill=theme.BORDER_DIVIDER, width=1)
        tx = cx0 + (22 if idx > 0 else 0)
        draw.text((tx, y_kpi + 16), lbl, font=f_kpi_lbl, fill=theme.TEXT_MUTED)
        fitted_v = canvas.truncate_text(draw, val, f_kpi_val, col_w - 32)
        draw.text((tx, y_kpi + 42), fitted_v, font=f_kpi_val, fill=col)

    # ---------------- Section 1: TOP 3 Podium Showcase ----------------
    max_val = max((r.value for r in rows), default=1) or 1
    if podium_rows:
        gap = 20
        n_pod = len(podium_rows)
        card_w = (w - pad * 2 - gap * (n_pod - 1)) // n_pod
        for idx, row in enumerate(podium_rows):
            px0 = pad + idx * (card_w + gap)
            px1 = px0 + card_w
            py0, py1 = y_podium, y_podium + theme.PODIUM_H
            stripe, badge_bg, badge_fg = theme.PODIUM_METALS[min(idx, 2)]

            canvas.draw_elevated_card(draw, (px0, py0, px1, py1), radius=16, top_stripe=stripe)

            # Top metadata line: Rank pill on left, Tier/Class/Nation on right
            rank_txt = f"NO.{row.rank:02d}"
            rw, _ = canvas.measure_text(draw, rank_txt, f_pod_rank)
            draw.rounded_rectangle(
                [px0 + 20, py0 + 20, px0 + 20 + rw + 22, py0 + 52],
                radius=8,
                fill=badge_bg,
            )
            draw.text((px0 + 31, py0 + 22), rank_txt, font=f_pod_rank, fill=badge_fg)

            meta_str, class_col = _meta_parts(row)
            meta_str = canvas.truncate_text(draw, meta_str, f_pod_meta, card_w - rw - 76)
            mw, _ = canvas.measure_text(draw, meta_str, f_pod_meta)
            dot_x = px1 - 20 - mw - 14
            draw.ellipse([dot_x, py0 + 32, dot_x + 8, py0 + 40], fill=class_col)
            draw.text((px1 - 20 - mw, py0 + 26), meta_str, font=f_pod_meta, fill=theme.TEXT_BODY)

            # Official WG Warship Artwork Stage
            stage_box = (px0 + 20, py0 + 64, px1 - 20, py0 + 186)
            draw.rounded_rectangle(list(stage_box), radius=12, fill=theme.SURFACE_STAGE)
            canvas.paste_ship_render(
                img,
                row.icon_path,
                (stage_box[0] + 10, stage_box[1] + 6, stage_box[2] - 10, stage_box[3] - 6),
                fallback_type=row.ship_type,
            )

            # Ship Name (pure gold for premium/special, dark ink for tech-tree — NO star!)
            ship_label = canvas.truncate_text(draw, row.ship_name, f_pod_ship, card_w - 40)
            draw.text((px0 + 20, py0 + 198), ship_label, font=f_pod_ship, fill=_ship_name_color(row))

            # Subtle divider + Big Metric Value + Battles
            draw.line([(px0 + 20, py0 + 240), (px1 - 20, py0 + 240)], fill=theme.BORDER_DIVIDER, width=1)

            val_str = _fmt_value(row.value, report.metric.unit_suffix)
            fitted_val = canvas.truncate_text(draw, val_str, f_pod_val, card_w - 130)
            draw.text((px0 + 20, py0 + 250), fitted_val, font=f_pod_val, fill=theme.TEXT_INK)

            bt_str = f"{row.battles:,} 场"
            bw, _ = canvas.measure_text(draw, bt_str, f_pod_bt)
            draw.text((px1 - 20 - bw, py0 + 266), bt_str, font=f_pod_bt, fill=theme.TEXT_MUTED)

            # Slim bottom proportion bar inside podium card
            canvas.draw_slim_bar(
                draw,
                px0 + 20,
                py1 - 16,
                card_w - 40,
                5,
                row.value / max_val,
                fill=stripe,
            )

    # ---------------- Section 2: Ranks #4-#N Editorial Data Table ----------------
    if table_rows:
        ty0 = y_after_podium + 24
        th_total = theme.TABLE_HEADER_H + len(table_rows) * theme.TABLE_ROW_H + 8
        canvas.draw_elevated_card(draw, (pad, ty0, w - pad, ty0 + th_total), radius=16)

        # Column positions
        c_rank = pad + 26
        c_icon = pad + 82
        c_ship = pad + 202
        c_bar = w - pad - 420
        bar_w = 156
        c_bt_right = w - pad - 178
        c_val_right = w - pad - 28

        # Table header strip
        draw.rounded_rectangle(
            [pad + 1, ty0 + 1, w - pad - 1, ty0 + theme.TABLE_HEADER_H],
            radius=14,
            fill=(248, 250, 252),
        )
        draw.rectangle([pad + 1, ty0 + 24, w - pad - 1, ty0 + theme.TABLE_HEADER_H], fill=(248, 250, 252))
        draw.line([(pad + 1, ty0 + theme.TABLE_HEADER_H), (w - pad - 1, ty0 + theme.TABLE_HEADER_H)], fill=theme.BORDER_CARD, width=1)

        hy = ty0 + 13
        draw.text((c_rank, hy), "排名", font=f_th, fill=theme.TEXT_MUTED)
        draw.text((c_icon + 8, hy), "舰船图鉴与名称", font=f_th, fill=theme.TEXT_MUTED)
        draw.text((c_bar, hy), "峰值占比", font=f_th, fill=theme.TEXT_MUTED)
        h_bt = "场次"
        h_val = report.metric.cn_label
        draw.text((c_bt_right - canvas.measure_text(draw, h_bt, f_th)[0], hy), h_bt, font=f_th, fill=theme.TEXT_MUTED)
        draw.text((c_val_right - canvas.measure_text(draw, h_val, f_th)[0], hy), h_val, font=f_th, fill=theme.TEXT_MUTED)

        ry = ty0 + theme.TABLE_HEADER_H
        for idx, row in enumerate(table_rows):
            if idx % 2 == 1:
                draw.rectangle([pad + 2, ry, w - pad - 2, ry + theme.TABLE_ROW_H], fill=theme.SURFACE_ALT_ROW)
            if idx > 0:
                draw.line([(pad + 20, ry), (w - pad - 20, ry)], fill=theme.BORDER_DIVIDER, width=1)

            mid_y = ry + theme.TABLE_ROW_H // 2

            # Rank number
            rank_s = f"{row.rank:02d}"
            draw.text((c_rank + 4, mid_y - 13), rank_s, font=f_tr_rank, fill=theme.TEXT_MUTED)

            # Official WG warship thumbnail
            icon_box = (c_icon, ry + 8, c_icon + 104, ry + theme.TABLE_ROW_H - 8)
            draw.rounded_rectangle(list(icon_box), radius=8, fill=theme.SURFACE_STAGE)
            canvas.paste_ship_render(
                img,
                row.icon_path,
                (icon_box[0] + 4, icon_box[1] + 3, icon_box[2] - 4, icon_box[3] - 3),
                fallback_type=row.ship_type,
            )

            # Ship Name + Clean Metadata Caption
            ship_max_w = c_bar - c_ship - 20
            ship_s = canvas.truncate_text(draw, row.ship_name, f_tr_ship, ship_max_w)
            draw.text((c_ship, ry + 11), ship_s, font=f_tr_ship, fill=_ship_name_color(row))

            meta_s, class_col = _meta_parts(row)
            meta_s = canvas.truncate_text(draw, meta_s, f_tr_meta, ship_max_w - 16)
            draw.ellipse([c_ship, ry + 48, c_ship + 8, ry + 56], fill=class_col)
            draw.text((c_ship + 14, ry + 42), meta_s, font=f_tr_meta, fill=theme.TEXT_MUTED)

            # Slim progress bar + %
            frac = row.value / max_val
            pct_s = f"{frac * 100:.0f}%"
            draw.text((c_bar, ry + 18), pct_s, font=f_tr_pct, fill=theme.TEXT_MUTED)
            canvas.draw_slim_bar(draw, c_bar, ry + 42, bar_w, 7, frac, fill=theme.BAR_FILL_STD)

            # Battles count
            bt_s = f"{row.battles:,} 场"
            bw, _ = canvas.measure_text(draw, bt_s, f_tr_bt)
            draw.text((c_bt_right - bw, mid_y - 11), bt_s, font=f_tr_bt, fill=theme.TEXT_BODY)

            # Record Value
            val_s = _fmt_value(row.value, report.metric.unit_suffix)
            vw, _ = canvas.measure_text(draw, val_s, f_tr_val)
            draw.text((c_val_right - vw, mid_y - 15), val_s, font=f_tr_val, fill=theme.TEXT_INK)

            ry += theme.TABLE_ROW_H

    # ---------------- Editorial Footer ----------------
    fy = total_h - theme.FOOTER_H
    draw.line([(pad, fy), (w - pad, fy)], fill=theme.BORDER_CARD, width=1)
    src = "Lesta Official API (korabli.su)" if report.region.is_lesta else "Wargaming Official API"
    left_f = f"数据源：{src}  ·  生成时间 {report.generated_at}"
    draw.text((pad, fy + 20), left_f, font=f_foot, fill=theme.TEXT_MUTED)

    right_f = "astrbot_plugin_wows_top_record v2.0  ·  每船最多一条纪录 · 金色船名为加值/特种"
    rw, _ = canvas.measure_text(draw, right_f, f_foot)
    draw.text((w - pad - rw, fy + 20), right_f, font=f_foot, fill=theme.TEXT_MUTED)

    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_help_card(plugin_version: str = "2.0.0") -> bytes:
    """Render a crisp Editorial Porcelain & Brass command reference manual."""
    w = theme.CARD_WIDTH
    h = 890
    pad = theme.OUTER_PAD

    img = canvas.build_editorial_canvas(w, h)
    draw = ImageDraw.Draw(img, "RGBA")

    f_eyebrow = theme.load_font(15, bold=True)
    f_title = theme.load_font(42, bold=True)
    f_sub = theme.load_font(18, bold=False)
    f_sec = theme.load_font(20, bold=True)
    f_cmd = theme.load_font(22, bold=True)
    f_desc = theme.load_font(18, bold=False)
    f_tag = theme.load_font(17, bold=True)
    f_foot = theme.load_font(16, bold=False)

    # Masthead
    draw.text(
        (pad, 24),
        f"WORLD OF WARSHIPS  ·  COMMAND MANUAL v{plugin_version}",
        font=f_eyebrow,
        fill=theme.BRASS_RULE,
    )
    draw.text((pad, 48), "单船历史纪录榜 · 指令指南", font=f_title, fill=theme.TEXT_LIGHT)
    draw.text(
        (pad, 108),
        "支持 /wws 与 /wows 指令前缀 · 自动拉取 WG 官方中文船名与战舰图鉴立绘",
        font=f_sub,
        fill=theme.TEXT_LIGHT_SUB,
    )

    # Card 1: Commands Table
    y = theme.MASTHEAD_H + 28
    cmds = [
        ("/wws 绑定 <服务器> <昵称>", "绑定个人账号（支持 /wws bind）"),
        ("/wws 解绑", "解除当前绑定（支持 /wws unbind）"),
        ("/wws me <项目> [N]", "查询已绑定账号的单船纪录（N=1~20，默认 10）"),
        ("/wws <服务器> <昵称> <项目> [N]", "直接查询任意玩家的单船纪录"),
        ("/wws help / /wws 帮助", "显示本指令帮助卡"),
    ]
    c1_h = 56 + len(cmds) * 52 + 12
    canvas.draw_elevated_card(draw, (pad, y, w - pad, y + c1_h), radius=16, top_stripe=theme.BRASS_RULE)
    draw.text((pad + 26, y + 20), "核心指令一览", font=f_sec, fill=theme.TEXT_INK)
    draw.line([(pad + 24, y + 54), (w - pad - 24, y + 54)], fill=theme.BORDER_DIVIDER, width=1)
    cy = y + 68
    for idx, (cmd_t, desc_t) in enumerate(cmds):
        if idx > 0:
            draw.line([(pad + 24, cy - 10), (w - pad - 24, cy - 10)], fill=theme.BORDER_DIVIDER, width=1)
        draw.text((pad + 26, cy), cmd_t, font=f_cmd, fill=(24, 88, 148))
        draw.text((pad + 470, cy + 3), desc_t, font=f_desc, fill=theme.TEXT_BODY)
        cy += 52

    # Card 2 & Card 3 side-by-side: Metrics & Servers
    y2 = y + c1_h + 24
    col_gap = 22
    half_w = (w - pad * 2 - col_gap) // 2
    card_mid_h = 266

    # Left: Metrics
    canvas.draw_elevated_card(draw, (pad, y2, pad + half_w, y2 + card_mid_h), radius=16)
    draw.text((pad + 26, y2 + 20), "支持的统计项目", font=f_sec, fill=theme.TEXT_INK)
    draw.line([(pad + 24, y2 + 54), (pad + half_w - 24, y2 + 54)], fill=theme.BORDER_DIVIDER, width=1)
    metrics_rows = [
        ("damage / 伤害", "单场最高伤害"),
        ("xp / exp / 经验", "单场最高基础经验（默认 ÷1.65）"),
        ("frags / 击沉", "单场最高击沉艘数"),
        ("planes / 击落", "单场最高击落飞机"),
        ("spotted / 点亮", "单场最高点亮敌舰"),
        ("agro / 潜在伤害", "单场最高潜在伤害"),
    ]
    my = y2 + 68
    for alias, desc in metrics_rows:
        draw.text((pad + 26, my), alias, font=f_tag, fill=theme.TEXT_PREMIUM_GOLD)
        draw.text((pad + 225, my), desc, font=f_desc, fill=theme.TEXT_BODY)
        my += 31

    # Right: Servers + Examples
    rx0 = pad + half_w + col_gap
    canvas.draw_elevated_card(draw, (rx0, y2, w - pad, y2 + card_mid_h), radius=16)
    draw.text((rx0 + 26, y2 + 20), "服务器与常用示例", font=f_sec, fill=theme.TEXT_INK)
    draw.line([(rx0 + 24, y2 + 54), (w - pad - 24, y2 + 54)], fill=theme.BORDER_DIVIDER, width=1)
    srv_items = ["亚服 asia", "欧服 eu", "美服 na", "俄服 ru (Lesta)"]
    sx = rx0 + 26
    sy = y2 + 70
    for s in srv_items:
        sw, _ = canvas.measure_text(draw, s, f_tag)
        draw.rounded_rectangle([sx, sy, sx + sw + 22, sy + 32], radius=8, fill=theme.SURFACE_STAGE, outline=theme.BORDER_CARD)
        draw.text((sx + 11, sy + 5), s, font=f_tag, fill=theme.TEXT_INK)
        sx += sw + 30

    ex_y = y2 + 124
    for lbl, ex in [
        ("绑定", "/wws 绑定 亚服 dhc316"),
        ("查伤害", "/wws me damage 10"),
        ("查经验", "/wws asia dhc316 xp 10"),
    ]:
        draw.rounded_rectangle([rx0 + 26, ex_y, rx0 + 102, ex_y + 30], radius=6, fill=(254, 245, 218))
        draw.text((rx0 + 38, ex_y + 4), lbl, font=f_tag, fill=theme.TEXT_PREMIUM_GOLD)
        draw.text((rx0 + 118, ex_y + 3), ex, font=f_tag, fill=(24, 88, 148))
        ex_y += 42

    # Footer
    fy = h - theme.FOOTER_H
    draw.line([(pad, fy), (w - pad, fy)], fill=theme.BORDER_CARD, width=1)
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
    draw.text((pad, fy + 20), f"数据源：Wargaming / Lesta 官方 API  ·  生成时间 {now_s}", font=f_foot, fill=theme.TEXT_MUTED)
    tip = "请在 AstrBot 插件设置中填写您的 application_id"
    tw, _ = canvas.measure_text(draw, tip, f_foot)
    draw.text((w - pad - tw, fy + 20), tip, font=f_foot, fill=theme.TEXT_MUTED)

    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
