"""Editorial Porcelain & Brass card renderers with WG official warship artwork."""
from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import TYPE_CHECKING

from PIL import ImageDraw

from . import canvas, theme

if TYPE_CHECKING:
    from ..core.models import RecordsReport, ShipProfileReport, ShipRecordRow


def _fmt_value(value: int, suffix: str) -> str:
    return f"{value:,}{suffix}"


def _ship_name_color(is_premium: bool, is_special: bool) -> tuple[int, int, int]:
    """Premium and special ships render in pure brushed gold (no star prefix)."""
    if is_premium or is_special:
        return theme.TEXT_PREMIUM_GOLD
    return theme.TEXT_INK


def _tier_text(tier: int | None) -> str:
    if tier is None:
        return ""
    if tier >= 11:
        return "超战"
    return f"T{tier} {theme.TIER_LABELS.get(tier, '')}".strip()


def _meta_parts_from_fields(
    tier: int | None, ship_type: str | None, nation: str | None
) -> tuple[str, tuple[int, int, int]]:
    """Build clean editorial metadata caption & ship-class dot color."""
    pieces: list[str] = []
    t_txt = _tier_text(tier)
    if t_txt:
        pieces.append(t_txt)
    type_cn, type_col = theme.SHIP_TYPE_STYLE.get(
        ship_type or "",
        (ship_type or "", theme.TEXT_MUTED),
    )
    if type_cn:
        pieces.append(type_cn)
    if nation:
        pieces.append(theme.NATION_CN.get(nation, nation.upper()))
    return " · ".join(pieces) if pieces else "战舰", type_col


def _meta_parts(row: ShipRecordRow) -> tuple[str, tuple[int, int, int]]:
    return _meta_parts_from_fields(row.tier, row.ship_type, row.nation)


def _draw_commander_nameplate(
    draw: ImageDraw.ImageDraw,
    w: int,
    pad: int,
    region_cn: str,
    region_code: str,
    nickname: str,
    account_id: int,
) -> int:
    """Draw the right-aligned commander nameplate in the masthead; return plate_x0."""
    plate_w = 400
    plate_x0 = w - pad - plate_w
    f_cmd_tag = theme.load_font(15, bold=True)
    f_cmd_id = theme.load_font(16, bold=False)

    draw.rounded_rectangle(
        [plate_x0, 24, w - pad, 124],
        radius=12,
        fill=(255, 255, 255, 16),
        outline=(255, 255, 255, 42),
        width=1,
    )
    reg_label = f"{region_cn}  ·  {region_code.upper()}"
    draw.text((plate_x0 + 20, 34), reg_label, font=f_cmd_tag, fill=theme.BRASS_RULE)
    name_max_w = plate_w - 40
    chosen_font = theme.load_font(23, bold=True)
    for sz in (30, 26, 23):
        cand = theme.load_font(sz, bold=True)
        if canvas.measure_text(draw, nickname, cand)[0] <= name_max_w:
            chosen_font = cand
            break
    fitted_nick = canvas.truncate_text(draw, nickname, chosen_font, name_max_w)
    draw.text((plate_x0 + 20, 58), fitted_nick, font=chosen_font, fill=theme.TEXT_LIGHT)
    draw.text((plate_x0 + 20, 96), f"ID {account_id}", font=f_cmd_id, fill=theme.TEXT_LIGHT_SUB)
    return plate_x0


def format_records_text(report: RecordsReport) -> str:
    """Format a clean plain-text summary for text mode or image fallback."""
    lines = [
        f"【战舰世界 · {report.metric.cn_label}榜 TOP {report.top_n}】",
        f"玩家：{report.nickname}（{report.region.cn_name} · ID {report.account_id}）",
    ]
    if report.filter_desc:
        lines.append(f"筛选条件：{report.filter_desc}")
    best_str = (
        _fmt_value(report.account_best, report.metric.unit_suffix)
        if report.account_best is not None
        else "—"
    )
    ship_lbl = "符合条件" if report.filter_desc else "有战绩战舰"
    lines.append(
        f"总览：随机战 {report.battles:,} 场｜胜率 {report.win_rate:.2f}%｜"
        f"{ship_lbl} {report.total_ships:,} 艘｜账号最高 {best_str}"
    )
    if report.metric.value == "xp":
        xp_note = "基础经验（÷1.65）" if report.xp_mode == "base_165" else "官方原始值"
        lines.append(f"经验口径：{xp_note}")
    for row in report.rows:
        meta, _ = _meta_parts(row)
        val = _fmt_value(row.value, report.metric.unit_suffix)
        lines.append(f"{row.rank:02d}. {row.ship_name} [{meta}] {val}（{row.battles:,} 场）")
    lines.append("注：每船最多收录一条最高纪录，非全部场次排行。")
    return "\n".join(lines)


def format_ship_profile_text(profile: ShipProfileReport) -> str:
    """Format a clean plain-text single-ship peak profile."""
    meta, _ = _meta_parts_from_fields(profile.tier, profile.ship_type, profile.nation)
    tag = " · 加值/特种" if (profile.is_premium or profile.is_special) else ""
    xp_note = "基础 ÷1.65" if profile.xp_mode == "base_165" else "原始值"
    career = (
        f"生涯：{profile.battles:,} 场｜胜率 {profile.win_rate:.2f}%｜"
        f"存活率 {profile.survival_rate:.1f}%｜场均伤害 {profile.avg_damage:,}｜"
        f"场均击沉 {profile.avg_frags:.2f} 艘"
    )
    if profile.main_battery_hit_rate is not None:
        career += f"｜主炮命中 {profile.main_battery_hit_rate:.1f}%"
    lines = [
        f"【战舰世界 · 单船巅峰档案】",
        f"战舰：{profile.ship_name} [{meta}{tag}]",
        f"玩家：{profile.nickname}（{profile.region.cn_name} · ID {profile.account_id}）",
        career,
        "历史单场最高六维：",
        f"· 单场伤害：{profile.max_damage:,}",
        f"· 单场经验：{profile.max_xp:,} XP（{xp_note}）",
        f"· 单场击沉：{profile.max_frags:,} 艘",
        f"· 单场击落：{profile.max_planes:,} 架",
        f"· 单场点亮：{profile.max_spotted:,} 艘",
        f"· 潜在伤害：{profile.max_agro:,}",
    ]
    return "\n".join(lines)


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
    f_filter_badge = theme.load_font(16, bold=True)
    f_sub = theme.load_font(18, bold=False)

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
    plate_x0 = _draw_commander_nameplate(
        draw,
        w,
        pad,
        report.region.cn_name,
        report.region.value,
        report.nickname,
        report.account_id,
    )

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
    ptw, _ = canvas.measure_text(draw, pill_txt, f_top_badge)
    pill_end = pill_x + ptw + 26
    draw.rounded_rectangle(
        [pill_x, 62, pill_end, 96],
        radius=17,
        fill=(202, 154, 58, 38),
        outline=theme.BRASS_RULE,
        width=1,
    )
    draw.text((pill_x + 13, 66), pill_txt, font=f_top_badge, fill=(247, 214, 134))

    # Optional active filter pill right next to TOP N
    if report.filter_desc:
        fp_x = pill_end + 12
        avail_w = plate_x0 - 20 - fp_x
        if avail_w > 96:
            f_txt = canvas.truncate_text(
                draw, f"筛选：{report.filter_desc}", f_filter_badge, avail_w - 24
            )
            ftw, _ = canvas.measure_text(draw, f_txt, f_filter_badge)
            draw.rounded_rectangle(
                [fp_x, 64, fp_x + ftw + 22, 94],
                radius=15,
                fill=(255, 255, 255, 22),
                outline=(180, 200, 226, 95),
                width=1,
            )
            draw.text((fp_x + 11, 69), f_txt, font=f_filter_badge, fill=(228, 238, 250))

    if report.metric.value == "xp":
        if report.xp_mode == "base_165":
            sub_text = "随机战单船历史最高纪录 · 经验已按战舰高账 ÷1.65 换算为基础经验"
        else:
            sub_text = "随机战单船历史最高纪录 · 经验为官方 API 原始值（含当时高账加成）"
    else:
        sub_text = "随机战单船历史最高纪录 · 每艘战舰至多收录其历史最佳一场"
    sub_text = canvas.truncate_text(draw, sub_text, f_sub, plate_x0 - pad - 20)
    draw.text((pad, 108), sub_text, font=f_sub, fill=theme.TEXT_LIGHT_SUB)

    # ---------------- Integrated Crisp White KPI Band ----------------
    draw.rectangle([0, y_kpi, w, y_kpi + theme.KPI_BAND_H], fill=theme.SURFACE_WHITE)
    draw.line([(0, y_kpi + theme.KPI_BAND_H), (w, y_kpi + theme.KPI_BAND_H)], fill=theme.BORDER_CARD, width=1)

    best_str = (
        _fmt_value(report.account_best, report.metric.unit_suffix)
        if report.account_best is not None
        else "—"
    )
    ship_kpi_label = "符合条件战舰" if report.filter_desc else "有战绩战舰"
    kpis = [
        ("随机战总场次", f"{report.battles:,}", theme.TEXT_INK),
        ("综合胜率", f"{report.win_rate:.2f}%", theme.win_rate_color(report.win_rate)),
        (ship_kpi_label, f"{report.total_ships:,} 艘", (24, 102, 162)),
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
            draw.text(
                (px0 + 20, py0 + 198),
                ship_label,
                font=f_pod_ship,
                fill=_ship_name_color(row.is_premium, row.is_special),
            )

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
            draw.text(
                (c_ship, ry + 11),
                ship_s,
                font=f_tr_ship,
                fill=_ship_name_color(row.is_premium, row.is_special),
            )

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

    right_f = "astrbot_plugin_wows_top_record v2.1  ·  每船最多一条纪录 · 金色船名为加值/特种"
    rw, _ = canvas.measure_text(draw, right_f, f_foot)
    draw.text((w - pad - rw, fy + 20), right_f, font=f_foot, fill=theme.TEXT_MUTED)

    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_ship_profile_card(profile: ShipProfileReport) -> bytes:
    """Render an Editorial Porcelain & Brass Single-Ship Peak Profile Card."""
    w = theme.CARD_WIDTH
    pad = theme.OUTER_PAD
    total_h = 892

    img = canvas.build_editorial_canvas(w, total_h)
    draw = ImageDraw.Draw(img, "RGBA")

    f_eyebrow = theme.load_font(15, bold=True)
    f_title = theme.load_font(42, bold=True)
    f_pill = theme.load_font(18, bold=True)
    f_sub = theme.load_font(18, bold=False)

    f_meta = theme.load_font(18, bold=False)
    f_tag = theme.load_font(15, bold=True)
    f_kpi_lbl = theme.load_font(15, bold=False)
    f_kpi_val = theme.load_font(26, bold=True)
    f_career_sub = theme.load_font(16, bold=False)

    f_sec = theme.load_font(20, bold=True)
    f_sec_sub = theme.load_font(15, bold=False)
    f_card_lbl = theme.load_font(17, bold=True)
    f_card_tag = theme.load_font(14, bold=True)
    f_card_val = theme.load_font(38, bold=True)
    f_card_note = theme.load_font(15, bold=False)
    f_foot = theme.load_font(16, bold=False)

    # ---------------- Masthead ----------------
    plate_x0 = _draw_commander_nameplate(
        draw,
        w,
        pad,
        profile.region.cn_name,
        profile.region.value,
        profile.nickname,
        profile.account_id,
    )

    draw.text(
        (pad, 24),
        "WORLD OF WARSHIPS  ·  SINGLE-SHIP PEAK ARCHIVE",
        font=f_eyebrow,
        fill=theme.BRASS_RULE,
    )
    title_str = "单船巅峰档案"
    draw.text((pad, 48), title_str, font=f_title, fill=theme.TEXT_LIGHT)
    tw, _ = canvas.measure_text(draw, title_str, f_title)

    tier_badge = _tier_text(profile.tier)
    type_cn = theme.SHIP_TYPE_STYLE.get(profile.ship_type or "", ("", theme.TEXT_MUTED))[0]
    badge_str = " · ".join(p for p in (tier_badge, type_cn) if p)
    if badge_str:
        px = pad + tw + 18
        bw, _ = canvas.measure_text(draw, badge_str, f_pill)
        if px + bw + 26 < plate_x0 - 16:
            draw.rounded_rectangle(
                [px, 60, px + bw + 26, 94],
                radius=17,
                fill=(202, 154, 58, 38),
                outline=theme.BRASS_RULE,
                width=1,
            )
            draw.text((px + 13, 66), badge_str, font=f_pill, fill=(247, 214, 134))

    xp_sub = "基础经验 ÷1.65" if profile.xp_mode == "base_165" else "经验原始值"
    sub_text = f"随机战单船六维历史最高纪录与生涯场均表现 · {xp_sub}"
    draw.text(
        (pad, 108),
        canvas.truncate_text(draw, sub_text, f_sub, plate_x0 - pad - 20),
        font=f_sub,
        fill=theme.TEXT_LIGHT_SUB,
    )

    # ---------------- Hero Ship Showcase Card ----------------
    y_hero = theme.MASTHEAD_H + 26
    hero_h = 252
    hero_stripe = (
        theme.TEXT_PREMIUM_GOLD
        if (profile.is_premium or profile.is_special)
        else (36, 88, 138)
    )
    canvas.draw_elevated_card(
        draw, (pad, y_hero, w - pad, y_hero + hero_h), radius=16, top_stripe=hero_stripe
    )

    # Left Warship Artwork Stage
    stage_box = (pad + 24, y_hero + 24, pad + 444, y_hero + hero_h - 24)
    draw.rounded_rectangle(list(stage_box), radius=14, fill=theme.SURFACE_STAGE)
    canvas.paste_ship_render(
        img,
        profile.icon_path,
        (stage_box[0] + 16, stage_box[1] + 10, stage_box[2] - 16, stage_box[3] - 10),
        fallback_type=profile.ship_type,
    )

    # Right Ship Identity & Career Stats
    rx0 = pad + 472
    rx1 = w - pad - 24
    right_w = rx1 - rx0

    ship_font = theme.load_font(28, bold=True)
    for sz in (40, 34, 28):
        cand = theme.load_font(sz, bold=True)
        if canvas.measure_text(draw, profile.ship_name, cand)[0] <= right_w:
            ship_font = cand
            break
    fitted_ship = canvas.truncate_text(draw, profile.ship_name, ship_font, right_w)
    draw.text(
        (rx0, y_hero + 24),
        fitted_ship,
        font=ship_font,
        fill=_ship_name_color(profile.is_premium, profile.is_special),
    )

    meta_str, class_col = _meta_parts_from_fields(
        profile.tier, profile.ship_type, profile.nation
    )
    draw.ellipse([rx0, y_hero + 86, rx0 + 10, y_hero + 96], fill=class_col)
    draw.text((rx0 + 18, y_hero + 78), meta_str, font=f_meta, fill=theme.TEXT_BODY)

    if profile.is_premium or profile.is_special:
        badge_lbl = "加值战舰" if profile.is_premium else "特种战舰"
        mw, _ = canvas.measure_text(draw, meta_str, f_meta)
        bx = rx0 + 30 + mw
        btw, _ = canvas.measure_text(draw, badge_lbl, f_tag)
        if bx + btw + 20 <= rx1:
            draw.rounded_rectangle(
                [bx, y_hero + 77, bx + btw + 18, y_hero + 103],
                radius=6,
                fill=(254, 245, 218),
                outline=(226, 188, 108),
                width=1,
            )
            draw.text((bx + 9, y_hero + 80), badge_lbl, font=f_tag, fill=theme.TEXT_PREMIUM_GOLD)

    draw.line([(rx0, y_hero + 114), (rx1, y_hero + 114)], fill=theme.BORDER_DIVIDER, width=1)

    career_kpis = [
        ("随机战场次", f"{profile.battles:,} 场", theme.TEXT_INK),
        ("胜率", f"{profile.win_rate:.2f}%", theme.win_rate_color(profile.win_rate)),
        ("存活率", f"{profile.survival_rate:.1f}%", (24, 102, 162)),
        ("场均伤害", f"{profile.avg_damage:,}", theme.TEXT_INK),
    ]
    cw = right_w // 4
    for idx, (lbl, val, col) in enumerate(career_kpis):
        kx = rx0 + idx * cw
        if idx > 0:
            draw.line([(kx, y_hero + 128), (kx, y_hero + 186)], fill=theme.BORDER_DIVIDER, width=1)
        tx = kx + (16 if idx > 0 else 0)
        draw.text((tx, y_hero + 126), lbl, font=f_kpi_lbl, fill=theme.TEXT_MUTED)
        draw.text(
            (tx, y_hero + 150),
            canvas.truncate_text(draw, val, f_kpi_val, cw - 20),
            font=f_kpi_val,
            fill=col,
        )

    sub_pieces = [
        f"场均击沉 {profile.avg_frags:.2f} 艘",
        f"场均经验 {profile.avg_xp:,}",
        f"场均潜在 {profile.avg_agro:,}",
    ]
    if profile.main_battery_hit_rate is not None:
        sub_pieces.append(f"主炮命中 {profile.main_battery_hit_rate:.1f}%")
    career_line = canvas.truncate_text(
        draw, "  ·  ".join(sub_pieces), f_career_sub, right_w
    )
    draw.text((rx0, y_hero + 204), career_line, font=f_career_sub, fill=theme.TEXT_MUTED)

    # ---------------- Six-Dimension Peak Records Grid (2 x 3) ----------------
    y_sec = y_hero + hero_h + 26
    draw.text((pad, y_sec), "历史单场最高六维纪录", font=f_sec, fill=theme.TEXT_INK)
    sec_hint = "单船各维度随机战历史峰值（各项可来自不同对局）"
    shw, _ = canvas.measure_text(draw, sec_hint, f_sec_sub)
    draw.text((w - pad - shw, y_sec + 5), sec_hint, font=f_sec_sub, fill=theme.TEXT_MUTED)

    dmg_note = (
        f"约为场均伤害 {profile.max_damage / profile.avg_damage:.2f} 倍"
        if profile.avg_damage > 0 and profile.max_damage > 0
        else "单场最高输出纪录"
    )
    xp_tag = "÷1.65 基础" if profile.xp_mode == "base_165" else "API 原始值"
    peak_cards = [
        (
            "单场最高伤害",
            f"{profile.max_damage:,}" if profile.max_damage > 0 else "—",
            dmg_note,
            "",
            (212, 155, 38),
        ),
        (
            "单场最高经验",
            f"{profile.max_xp:,} XP" if profile.max_xp > 0 else "—",
            "随机战单场历史最高经验",
            xp_tag,
            (36, 88, 138),
        ),
        (
            "单场最高击沉",
            f"{profile.max_frags:,} 艘" if profile.max_frags > 0 else "—",
            f"生涯场均 {profile.avg_frags:.2f} 艘",
            "",
            (198, 92, 46),
        ),
        (
            "单场最高击落",
            f"{profile.max_planes:,} 架" if profile.max_planes > 0 else "—",
            "单场防空击落敌机峰值",
            "",
            (118, 76, 186),
        ),
        (
            "单场最高点亮",
            f"{profile.max_spotted:,} 艘" if profile.max_spotted > 0 else "—",
            "单场首次点亮敌舰峰值",
            "",
            (28, 142, 92),
        ),
        (
            "单场潜在伤害",
            f"{profile.max_agro:,}" if profile.max_agro > 0 else "—",
            f"生涯场均 {profile.avg_agro:,}",
            "",
            (78, 98, 122),
        ),
    ]

    y_grid = y_sec + 36
    gap_x, gap_y = 20, 20
    card_w = (w - pad * 2 - gap_x * 2) // 3
    card_h = 148
    for idx, (label, val_str, note, tag_txt, accent) in enumerate(peak_cards):
        col_i = idx % 3
        row_i = idx // 3
        cx0 = pad + col_i * (card_w + gap_x)
        cy0 = y_grid + row_i * (card_h + gap_y)
        cx1 = cx0 + card_w
        cy1 = cy0 + card_h
        canvas.draw_elevated_card(draw, (cx0, cy0, cx1, cy1), radius=14, top_stripe=accent)

        draw.text((cx0 + 22, cy0 + 20), label, font=f_card_lbl, fill=theme.TEXT_BODY)
        if tag_txt:
            tw_tag, _ = canvas.measure_text(draw, tag_txt, f_card_tag)
            draw.rounded_rectangle(
                [cx1 - 22 - tw_tag - 14, cy0 + 19, cx1 - 22, cy0 + 42],
                radius=6,
                fill=theme.SURFACE_STAGE,
            )
            draw.text((cx1 - 22 - tw_tag - 7, cy0 + 21), tag_txt, font=f_card_tag, fill=theme.TEXT_MUTED)

        fitted_val = canvas.truncate_text(draw, val_str, f_card_val, card_w - 44)
        val_col = theme.TEXT_INK if val_str != "—" else theme.TEXT_MUTED
        draw.text((cx0 + 22, cy0 + 56), fitted_val, font=f_card_val, fill=val_col)

        fitted_note = canvas.truncate_text(draw, note, f_card_note, card_w - 44)
        draw.text((cx0 + 22, cy0 + 112), fitted_note, font=f_card_note, fill=theme.TEXT_MUTED)

    # ---------------- Footer ----------------
    fy = total_h - theme.FOOTER_H
    draw.line([(pad, fy), (w - pad, fy)], fill=theme.BORDER_CARD, width=1)
    src = "Lesta Official API (korabli.su)" if profile.region.is_lesta else "Wargaming Official API"
    draw.text((pad, fy + 20), f"数据源：{src}  ·  生成时间 {profile.generated_at}", font=f_foot, fill=theme.TEXT_MUTED)
    right_f = "astrbot_plugin_wows_top_record v2.1  ·  金色船名为加值/特种"
    rw, _ = canvas.measure_text(draw, right_f, f_foot)
    draw.text((w - pad - rw, fy + 20), right_f, font=f_foot, fill=theme.TEXT_MUTED)

    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_help_card(plugin_version: str = "2.1.0") -> bytes:
    """Render a crisp Editorial Porcelain & Brass command reference manual."""
    w = theme.CARD_WIDTH
    h = 974
    pad = theme.OUTER_PAD

    img = canvas.build_editorial_canvas(w, h)
    draw = ImageDraw.Draw(img, "RGBA")

    f_eyebrow = theme.load_font(15, bold=True)
    f_title = theme.load_font(42, bold=True)
    f_sub = theme.load_font(18, bold=False)
    f_sec = theme.load_font(20, bold=True)
    f_cmd = theme.load_font(21, bold=True)
    f_desc = theme.load_font(17, bold=False)
    f_tag = theme.load_font(16, bold=True)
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
        "支持 /wws 与 /wows 前缀 · 支持筛选 TOP-N 与单船巅峰档案 · 亚服原版未和谐中文船名",
        font=f_sub,
        fill=theme.TEXT_LIGHT_SUB,
    )

    # Card 1: Commands Table
    y = theme.MASTHEAD_H + 26
    cmds = [
        ("/wws 绑定 <服务器> <昵称>", "绑定个人账号（支持 /wws bind）"),
        ("/wws 解绑", "解除当前绑定（支持 /wws unbind）"),
        ("/wws me <项目> [N] [筛选]", "查已绑定账号单船纪录（N=1~20，可叠加等级/舰种/系别）"),
        ("/wws <服务器> <昵称> <项目> [N] [筛选]", "直接查询任意玩家单船纪录，同样支持筛选条件"),
        ("/wws me 船 <船名>", "查询已绑定账号指定战舰的六维巅峰档案（亦可用 ship）"),
        ("/wws <服务器> <昵称> 船 <船名>", "查询任意玩家指定战舰的六维巅峰档案"),
        ("/wws help / /wws 帮助", "显示本指令帮助卡"),
    ]
    c1_h = 56 + len(cmds) * 48 + 12
    canvas.draw_elevated_card(draw, (pad, y, w - pad, y + c1_h), radius=16, top_stripe=theme.BRASS_RULE)
    draw.text((pad + 26, y + 18), "核心指令一览", font=f_sec, fill=theme.TEXT_INK)
    draw.line([(pad + 24, y + 52), (w - pad - 24, y + 52)], fill=theme.BORDER_DIVIDER, width=1)
    cy = y + 64
    for idx, (cmd_t, desc_t) in enumerate(cmds):
        if idx > 0:
            draw.line([(pad + 24, cy - 9), (w - pad - 24, cy - 9)], fill=theme.BORDER_DIVIDER, width=1)
        draw.text((pad + 26, cy), cmd_t, font=f_cmd, fill=(24, 88, 148))
        draw.text((pad + 506, cy + 3), desc_t, font=f_desc, fill=theme.TEXT_BODY)
        cy += 48

    # Card 2 & Card 3 side-by-side: Metrics & Servers/Examples
    y2 = y + c1_h + 22
    col_gap = 22
    half_w = (w - pad * 2 - col_gap) // 2
    card_mid_h = 286

    # Left: Metrics & Filter syntax
    canvas.draw_elevated_card(draw, (pad, y2, pad + half_w, y2 + card_mid_h), radius=16)
    draw.text((pad + 26, y2 + 18), "统计项目与筛选语法", font=f_sec, fill=theme.TEXT_INK)
    draw.line([(pad + 24, y2 + 52), (pad + half_w - 24, y2 + 52)], fill=theme.BORDER_DIVIDER, width=1)
    metrics_rows = [
        ("damage / 伤害", "单场最高伤害"),
        ("xp / exp / 经验", "单场最高基础经验（默认 ÷1.65）"),
        ("frags / 击沉", "单场最高击沉艘数"),
        ("planes / 击落", "单场最高击落飞机"),
        ("spotted / 点亮", "单场最高点亮敌舰"),
        ("agro / 潜在伤害", "单场最高潜在伤害"),
        ("筛选条件", "T8-T10/超战 · 战/巡/驱/航/潜 · 日/美/德系"),
    ]
    my = y2 + 64
    for alias, desc in metrics_rows:
        draw.text((pad + 26, my), alias, font=f_tag, fill=theme.TEXT_PREMIUM_GOLD)
        fitted_d = canvas.truncate_text(draw, desc, f_desc, half_w - 216)
        draw.text((pad + 194, my - 1), fitted_d, font=f_desc, fill=theme.TEXT_BODY)
        my += 30

    # Right: Servers + Examples
    rx0 = pad + half_w + col_gap
    canvas.draw_elevated_card(draw, (rx0, y2, w - pad, y2 + card_mid_h), radius=16)
    draw.text((rx0 + 26, y2 + 18), "服务器与常用示例", font=f_sec, fill=theme.TEXT_INK)
    draw.line([(rx0 + 24, y2 + 52), (w - pad - 24, y2 + 52)], fill=theme.BORDER_DIVIDER, width=1)
    srv_items = ["亚服 asia", "欧服 eu", "美服 na", "俄服 ru (Lesta)"]
    sx = rx0 + 26
    sy = y2 + 66
    for s in srv_items:
        sw, _ = canvas.measure_text(draw, s, f_tag)
        draw.rounded_rectangle([sx, sy, sx + sw + 20, sy + 30], radius=8, fill=theme.SURFACE_STAGE, outline=theme.BORDER_CARD)
        draw.text((sx + 10, sy + 5), s, font=f_tag, fill=theme.TEXT_INK)
        sx += sw + 26

    ex_y = y2 + 114
    for lbl, ex in [
        ("绑定", "/wws 绑定 亚服 dhc316"),
        ("榜单", "/wws me 伤害 10"),
        ("筛选", "/wws me 伤害 10 T8-T10 驱逐舰"),
        ("单船", "/wws me 船 猫鲨"),
    ]:
        draw.rounded_rectangle([rx0 + 26, ex_y, rx0 + 92, ex_y + 28], radius=6, fill=(254, 245, 218))
        draw.text((rx0 + 38, ex_y + 4), lbl, font=f_tag, fill=theme.TEXT_PREMIUM_GOLD)
        draw.text((rx0 + 106, ex_y + 3), ex, font=f_tag, fill=(24, 88, 148))
        ex_y += 39

    # Footer
    fy = h - theme.FOOTER_H
    draw.line([(pad, fy), (w - pad, fy)], fill=theme.BORDER_CARD, width=1)
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
    draw.text((pad, fy + 20), f"数据源：Wargaming / Lesta 官方 API  ·  生成时间 {now_s}", font=f_foot, fill=theme.TEXT_MUTED)
    tip = f"astrbot_plugin_wows_top_record v{plugin_version} · 每船最多一条纪录 · 非全部场次"
    tw, _ = canvas.measure_text(draw, tip, f_foot)
    draw.text((w - pad - tw, fy + 20), tip, font=f_foot, fill=theme.TEXT_MUTED)

    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
