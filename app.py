"""Streamlit dashboard for the Lab Coach monitoring MVP."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

import pandas as pd
import streamlit as st

from src.config import AppConfig, load_config
from src.pipeline import analyse, filter_requests, requests_to_dicts


# #region agent log (H1/H2/H3: discord_link column passes markdown instead of URL; vonhatcuong lab_coach; cam-on miss)
def _debug_log(hypothesis_id: str, message: str, **data) -> None:
    """Append a single NDJSON line to debug-35e40c.log for runtime evidence."""

    log_path = os.environ.get("DEBUG_LOG_PATH", "debug-35e40c.log")
    payload = {
        "sessionId": "35e40c",
        "id": f"log_{datetime.utcnow().timestamp()}",
        "timestamp": int(datetime.utcnow().timestamp() * 1000),
        "location": "app.py",
        "message": message,
        "data": data,
        "runId": "vonhatcuong-camon",
        "hypothesisId": hypothesis_id,
    }
    try:
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass
# #endregion agent log


STATUS_LABELS = {
    "processed": "Processed",
    "missed": "Missed",
    "needs_review": "Needs review",
    "candidate": "Candidate",
    "low_confidence": "Low confidence",
}


def _set_page_config() -> None:
    st.set_page_config(
        page_title="Lab Coach Monitor",
        page_icon="",
        layout="wide",
        initial_sidebar_state="expanded",
    )


def _ensure_state(config: AppConfig) -> None:
    if "config" not in st.session_state:
        st.session_state.config = config
    if "overrides" not in st.session_state:
        st.session_state.overrides = {
            "miss_after_minutes": config.sla.miss_after_minutes,
            "high_confidence_threshold": config.detection.high_confidence_threshold,
            "review_threshold": config.detection.review_threshold,
            "conversation_window_minutes": config.detection.conversation_window_minutes,
        }
    if "reviewed" not in st.session_state:
        st.session_state.reviewed = {}
    if "current_selection" not in st.session_state:
        st.session_state.current_selection = None


def _config_with_overrides(base: AppConfig) -> AppConfig:
    overrides = st.session_state.overrides
    cfg = AppConfig(
        roles=base.roles,
        detection=base.detection.__class__(
            conversation_window_minutes=int(overrides["conversation_window_minutes"]),
            high_confidence_threshold=float(overrides["high_confidence_threshold"]),
            review_threshold=float(overrides["review_threshold"]),
        ),
        sla=base.sla.__class__(
            miss_after_minutes=int(overrides["miss_after_minutes"]),
            use_export_timestamp_as_now=base.sla.use_export_timestamp_as_now,
        ),
        keywords=base.keywords,
    )
    return cfg


def _apply_review_overrides(requests_list) -> list:
    """Apply the per-session manual review state to a request list."""

    reviewed = st.session_state.reviewed
    adjusted = []
    for req in requests_list:
        action = reviewed.get(req.request_id)
        if action == "resolve":
            req = req.__class__(
                **{**req.__dict__, "status": "processed", "notes": req.notes + ("manual_resolve",)}
            )
        elif action == "dismiss":
            req = req.__class__(
                **{**req.__dict__, "status": "dismissed", "notes": req.notes + ("manual_dismiss",)}
            )
        adjusted.append(req)
    return adjusted


def _display_status_count(requests_list) -> dict:
    counts = {key: 0 for key in STATUS_LABELS}
    counts["dismissed"] = 0
    for req in requests_list:
        counts[req.status] = counts.get(req.status, 0) + 1
    return counts


def _format_minutes(value: float | None) -> str:
    if value is None:
        return "-"
    if value < 1:
        return f"{value * 60:.0f}s"
    if value < 60:
        return f"{value:.1f}m"
    return f"{value / 60:.1f}h"


def _render_sidebar() -> Path:
    cfg = st.session_state.config
    with st.sidebar:
        st.header("Input")
        uploaded = st.file_uploader(
            "Tải file Discord export (JSON)",
            type=["json"],
            help="Chọn file JSON từ Discord Chat Exporter hoặc để trống để dùng file mặc định.",
        )
        if uploaded is not None:
            tmp_path = Path(st.session_state.get("uploaded_path") or Path.cwd() / "_uploaded.json")
            tmp_path.write_bytes(uploaded.getvalue())
            st.session_state.uploaded_path = str(tmp_path)
            data_path = tmp_path
        else:
            default_path = Path("DATA channel..json")
            st.session_state.uploaded_path = str(default_path)
            data_path = default_path

        st.caption(f"Đang dùng: `{data_path.name}`")
        st.divider()
        st.header("Detection rules")
        st.session_state.overrides["high_confidence_threshold"] = st.slider(
            "Ngưỡng high confidence",
            min_value=0.2,
            max_value=0.95,
            value=float(st.session_state.overrides["high_confidence_threshold"]),
            step=0.05,
            help="Request có confidence ≥ ngưỡng này sẽ hiển thị ở trang chính.",
        )
        st.session_state.overrides["review_threshold"] = st.slider(
            "Ngưỡng cần review",
            min_value=0.1,
            max_value=0.9,
            value=float(st.session_state.overrides["review_threshold"]),
            step=0.05,
        )
        st.session_state.overrides["conversation_window_minutes"] = st.slider(
            "Cửa sổ hội thoại (phút)",
            min_value=15,
            max_value=480,
            value=int(st.session_state.overrides["conversation_window_minutes"]),
            step=15,
        )
        st.session_state.overrides["miss_after_minutes"] = st.slider(
            "SLA miss (phút)",
            min_value=10,
            max_value=720,
            value=int(st.session_state.overrides["miss_after_minutes"]),
            step=10,
        )
        st.divider()
        with st.expander("Cấu hình gốc (config.yaml)"):
            st.json(
                {
                    "roles": {
                        "lab_coach_role_id": cfg.lab_coach_role_id,
                        "coach_role_id": cfg.coach_role_id,
                        "mod_role_id": cfg.roles.mod_role_id,
                        "bot_user_ids": list(cfg.bot_user_ids),
                    },
                    "detection": cfg.detection.__dict__,
                    "sla": cfg.sla.__dict__,
                    "keywords": {
                        "request_terms": list(cfg.keywords.request_terms),
                        "ignore_terms": list(cfg.keywords.ignore_terms),
                    },
                }
            )
    return data_path


def _render_overview(requests_list) -> None:
    counts = _display_status_count(requests_list)
    total = len(requests_list)
    processed = counts.get("processed", 0)
    missed = counts.get("missed", 0)
    needs_review = counts.get("needs_review", 0) + counts.get("candidate", 0) + counts.get("low_confidence", 0)
    handled = processed + missed
    handled_pct = (processed / handled * 100.0) if handled else 0.0
    response_minutes = [
        r.response_minutes for r in requests_list if r.response_minutes is not None
    ]
    median_minutes = pd.Series(response_minutes).median() if response_minutes else None

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Tổng request", total)
    col2.metric("Processed", processed)
    col3.metric("Missed", missed)
    col4.metric("Cần review", needs_review)

    col5, col6, col7 = st.columns(3)
    col5.metric("Tỷ lệ xử lý", f"{handled_pct:.1f}%")
    col6.metric("Median response", _format_minutes(median_minutes))
    col7.metric(
        "Confidence trung vị",
        f"{pd.Series([r.confidence for r in requests_list]).median():.2f}"
        if requests_list
        else "-",
    )

    if counts.get("missed", 0):
        st.warning(
            f"Có {counts['missed']} request vượt SLA {st.session_state.overrides['miss_after_minutes']} phút "
            "mà chưa có Lab Coach phản hồi. Mở tab Miss queue để xử lý."
        )

    if requests_list:
        df = pd.DataFrame(requests_to_dicts(requests_list))
        df["status_label"] = df["status"].map(lambda s: STATUS_LABELS.get(s, s))
        chart = df["status_label"].value_counts().reset_index()
        chart.columns = ["status", "count"]
        st.bar_chart(chart, x="status", y="count", height=220)


def _render_filters(requests_list) -> list:
    st.subheader("Bộ lọc")
    status_options = sorted({r.status for r in requests_list}) or list(STATUS_LABELS)
    status_default = [s for s in ["missed", "needs_review", "processed", "candidate", "low_confidence"] if s in status_options]
    statuses = st.multiselect(
        "Trạng thái",
        options=status_options,
        default=status_default,
        format_func=lambda s: STATUS_LABELS.get(s, s),
    )
    requester_options = sorted({r.requester.display_name for r in requests_list})
    requesters = st.multiselect("Học viên", options=requester_options)
    coach_options = sorted({r.processed_by.display_name for r in requests_list if r.processed_by})
    coaches = st.multiselect("Lab Coach phản hồi", options=coach_options)
    min_conf = st.slider("Confidence tối thiểu", 0.0, 1.0, 0.0, 0.05)
    col1, col2 = st.columns(2)
    with col1:
        date_from = st.date_input("Từ ngày", value=None)
    with col2:
        date_to = st.date_input("Đến ngày", value=None)

    filtered = filter_requests(
        requests_list,
        statuses=status or None if (status := statuses) else None,
        requester_ids=[
            r.requester.id
            for r in requests_list
            if r.requester.display_name in requesters
        ]
        if requesters
        else None,
        coach_ids=[
            r.processed_by.id
            for r in requests_list
            if r.processed_by and r.processed_by.display_name in coaches
        ]
        if coaches
        else None,
        min_confidence=min_conf if min_conf > 0 else None,
        date_from=datetime.combine(date_from, datetime.min.time()) if date_from else None,
        date_to=datetime.combine(date_to, datetime.max.time()) if date_to else None,
    )
    return filtered


def _render_request_list(requests_list) -> None:
    if not requests_list:
        st.info("Không có request nào khớp bộ lọc.")
        return

    rows = requests_to_dicts(requests_list)
    df = pd.DataFrame(rows)
    df["status_label"] = df["status"].map(lambda s: STATUS_LABELS.get(s, s))
    df["created_at"] = pd.to_datetime(df["created_at"]).dt.strftime("%Y-%m-%d %H:%M")
    df["response_minutes"] = df["response_minutes"].apply(_format_minutes)
    df["discord_link"] = df["discord_url"].apply(
        lambda url: f"[Mở Discord]({url})" if isinstance(url, str) and url else "-"
    )
    df_show = df[
        [
            "status_label",
            "confidence",
            "created_at",
            "requester_name",
            "processed_by_name",
            "response_minutes",
            "root_content",
            "detected_keywords",
            "root_message_id",
            "discord_link",
        ]
    ].rename(
        columns={
            "status_label": "Trạng thái",
            "confidence": "Confidence",
            "created_at": "Thời gian",
            "requester_name": "Học viên",
            "processed_by_name": "Coach phản hồi",
            "response_minutes": "Phản hồi",
            "root_content": "Nội dung",
            "detected_keywords": "Từ khóa",
            "root_message_id": "Message ID",
            "discord_link": "Link Discord",
        }
    )
    st.markdown(
        "_Click vào cột **Link Discord** để mở message gốc trong Discord._",
    )
    st.dataframe(
        df_show,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Link Discord": st.column_config.LinkColumn(
                "Link Discord",
                help="Mở message gốc trong Discord",
                display_text="Mở Discord",
            ),
            "Message ID": st.column_config.TextColumn("Message ID", help="Discord message snowflake"),
            "Nội dung": st.column_config.TextColumn("Nội dung", width="large"),
        },
    )

    st.download_button(
        "Tải CSV",
        data=df.to_csv(index=False).encode("utf-8-sig"),
        file_name="lab_coach_requests.csv",
        mime="text/csv",
        help="Bao gồm cả cột guild_id / channel_id / discord_url để kiểm chứng.",
    )


def _render_coach_breakdown(requests_list) -> None:
    st.subheader("Phân tích theo Lab Coach")
    handled = [r for r in requests_list if r.processed_by is not None]
    if not handled:
        st.info("Chưa có request nào được Lab Coach phản hồi trong bộ lọc hiện tại.")
        return

    df = pd.DataFrame(requests_to_dicts(handled))
    summary = (
        df.groupby("processed_by_name")
        .agg(
            handled=("request_id", "count"),
            median_minutes=("response_minutes", "median"),
            max_minutes=("response_minutes", "max"),
        )
        .sort_values("handled", ascending=False)
    )
    st.dataframe(summary, use_container_width=True)
    st.bar_chart(summary["handled"], height=240)


def _render_miss_queue(requests_list) -> None:
    st.subheader("Miss queue")
    missed = [r for r in requests_list if r.status == "missed"]
    if not missed:
        st.success("Không có request bị miss trong bộ lọc hiện tại.")
        return

    missed.sort(key=lambda r: r.created_at)
    for req in missed:
        with st.container(border=True):
            cols = st.columns([4, 2, 2, 2])
            cols[0].markdown(
                f"**{req.requester.display_name}** · _{req.created_at.strftime('%Y-%m-%d %H:%M')}_\n\n"
                f"{req.root_content}"
            )
            cols[1].markdown(
                f"Confidence: **{req.confidence:.2f}**\n\n"
                f"Wait: **{_format_minutes(req.response_minutes)}**"
            )
            cols[2].markdown(
                "Từ khóa: " + (", ".join(req.detected_keywords) or "-") + "\n\n"
                f"Message ID: `{req.root_message_id}`\n\n"
                + (
                    f"[Mở trong Discord]({req.discord_url})"
                    if req.discord_url
                    else "_(thiếu guild/channel để dựng link)_"
                )
            )
            col3_buttons = cols[3].columns(2)
            if col3_buttons[0].button(
                "Đã xử lý",
                key=f"resolve-{req.request_id}",
                use_container_width=True,
            ):
                st.session_state.reviewed[req.request_id] = "resolve"
                st.rerun()
            if col3_buttons[1].button(
                "Bỏ qua",
                key=f"dismiss-{req.request_id}",
                use_container_width=True,
            ):
                st.session_state.reviewed[req.request_id] = "dismiss"
                st.rerun()


def _render_conversation_details(requests_list, messages_by_id) -> None:
    st.subheader("Chi tiết conversation")
    if not requests_list:
        st.info("Chọn request ở tab Request list để xem chi tiết.")
        return

    options = {
        f"{req.requester.display_name} – {req.created_at.strftime('%m-%d %H:%M')} – {STATUS_LABELS.get(req.status, req.status)}": req
        for req in requests_list
    }
    label = st.selectbox("Chọn request", options=list(options.keys()))
    if not label:
        return
    req = options[label]
    st.session_state.current_selection = req.request_id
    ids = set(req.message_ids)
    conv = [m for m in messages_by_id.values() if m.id in ids]
    conv.sort(key=lambda m: m.timestamp)
    for msg in conv:
        role = "Lab Coach" if "Lab Coach" in msg.author.role_names else ("Coach" if "Coach" in msg.author.role_names else "Học viên")
        link = req.discord_url and f"[Mở message]({req.discord_url.rsplit('/', 1)[0]}/{msg.id})"
        st.markdown(
            f"**{msg.author.display_name}** · _{msg.timestamp.strftime('%Y-%m-%d %H:%M:%S')}_ · {role}\n\n"
            f"{msg.content or '_(sticker/embed)_'}\n\n"
            f"Message ID: `{msg.id}`"
            + (f" · {link}" if link else "")
        )
        st.divider()


def _render_raw_review(requests_list) -> None:
    st.subheader("Review queue (low confidence / needs review)")
    flagged = [r for r in requests_list if r.status in {"needs_review", "candidate", "low_confidence"}]
    if not flagged:
        st.info("Không có request nào cần review thêm.")
        return
    df = pd.DataFrame(requests_to_dicts(flagged))
    df["status_label"] = df["status"].map(lambda s: STATUS_LABELS.get(s, s))
    df["created_at"] = pd.to_datetime(df["created_at"]).dt.strftime("%Y-%m-%d %H:%M")
    df["discord_link"] = df["discord_url"].apply(
        lambda url: url if isinstance(url, str) and url else ""
    )
    st.dataframe(
        df[
            [
                "status_label",
                "confidence",
                "created_at",
                "requester_name",
                "root_content",
                "detected_keywords",
                "root_message_id",
                "discord_link",
            ]
        ],
        use_container_width=True,
        hide_index=True,
        column_config={
            "discord_link": st.column_config.LinkColumn(
                "Link Discord",
                help="Mở message gốc trong Discord",
                display_text="Mở Discord",
            ),
        },
    )


def main() -> None:
    st.set_page_config(
        page_title="Lab Coach Monitor",
        page_icon="",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    # Required because Streamlit reruns the script on every interaction.
    st.markdown(
        "<style>div.block-container{padding-top:1.5rem;}</style>",
        unsafe_allow_html=True,
    )

    config = load_config()
    _ensure_state(config)

    data_path = _render_sidebar()
    if not Path(data_path).exists():
        st.error(f"Không tìm thấy file dữ liệu: {data_path}")
        st.stop()

    effective_config = _config_with_overrides(config)

    with st.spinner("Đang phân tích dữ liệu..."):
        parsed, raw_requests, debug = analyse(data_path, effective_config)
    messages_by_id = {m.id: m for m in parsed.messages}
    requests_list = _apply_review_overrides(raw_requests)

    st.title("Lab Coach Monitor")
    st.caption(
        f"File: `{Path(data_path).name}` · {debug['message_count']} messages · "
        f"{debug['lab_coach_count']} Lab Coach · {debug['candidate_count']} request candidates"
    )

    overview_tab, list_tab, coach_tab, miss_tab, conversation_tab, review_tab = st.tabs(
        [
            "Tổng quan",
            "Request list",
            "Theo Lab Coach",
            "Miss queue",
            "Conversation",
            "Review queue",
        ]
    )

    with overview_tab:
        _render_overview(requests_list)

    with list_tab:
        filtered = _render_filters(requests_list)
        _render_request_list(filtered)

    with coach_tab:
        _render_coach_breakdown(requests_list)

    with miss_tab:
        _render_miss_queue(requests_list)

    with conversation_tab:
        _render_conversation_details(requests_list, messages_by_id)

    with review_tab:
        _render_raw_review(requests_list)

    with st.expander("Thông tin pipeline & giới hạn", expanded=False):
        st.markdown(
            "- Dữ liệu lịch sử từ Discord export. Trạng thái `missed` dựa trên thời điểm export, "
            "không phải realtime.\n"
            "- Lớp ingest (`src/parser.py`) tách khỏi lớp phân tích (`src/detector.py`); có thể thay "
            "file export bằng Discord bot/webhook mà không phải đổi dashboard.\n"
            "- Từ khóa phát hiện và ngưỡng confidence chỉnh tại sidebar hoặc `config.yaml`.\n"
            "- Có thể tải CSV ở tab Request list để kiểm chứng thủ công."
        )
        st.json(
            {
                "lab_coach_ids": debug["lab_coach_ids"],
                "earliest_message": str(debug["earliest_message"]),
                "latest_message": str(debug["latest_message"]),
                "skipped_message_count": debug["skipped_message_count"],
            }
        )


if __name__ == "__main__":
    main()
