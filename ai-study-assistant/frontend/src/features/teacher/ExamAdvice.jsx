import { useCallback, useEffect, useState } from "react";
import { getErrorMessage, teacherApi } from "../../services/api";
import { LEVEL_NAMES, fmt } from "./labels";

import { msg } from "../../i18n/language";
import { useT } from "../../i18n/useT";

const NEED = [
  [msg("Đã vững"), "ok"],
  [msg("Cần kiểm tra thêm"), ""],
  [msg("Đang tiến bộ"), "warn"],
  [msg("Cần hỗ trợ"), "warn"],
];
const STATUS_NAMES = {
  support: msg("Cần hỗ trợ"),
  learning: msg("Đang tiến bộ"),
  unsure: msg("Cần kiểm tra thêm"),
  secure: msg("Đã vững"),
};
const POLL_MS = 5000;

function Step({ item, title }) {
  const t = useT();
  return (
    <div className="tc-advice-step">
      <b>{title}</b>
      <div>{item.text}</div>
      <div className="tc-muted">
        {t("Đạt {percent}% số điểm · {n} câu", { percent: item.percent, n: item.questions })} · {t(LEVEL_NAMES[item.level])}
        {item.wrong.length > 0 && ` · ${t("Xem câu {list}", { list: item.wrong.join(", ") })}`}
      </div>
      <p>
        <b>{t("Hoạt động gợi ý:")}</b> {item.activity}
      </p>
      {item.practice && (
        <p>
          <b>{t("Luyện trên app:")}</b> {item.practice}
        </p>
      )}
    </div>
  );
}

// What each pupil should work on after this test (app/school/advice.py): code picks the priorities and activities, the
// AI only words the paragraph. Polls while the AI is still writing.
export default function ExamAdvice({ examId }) {
  const t = useT();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () =>
      teacherApi
        .examAdvice(examId)
        .then((r) => {
          setData(r.data);
          setError(null);
          if (r.data.pupils.some((p) => p.new)) teacherApi.adviceSeen(examId).catch(() => {});
        })
        .catch((err) => setError(getErrorMessage(err, t("Không tải được gợi ý cho từng em.")))),
    [examId, t],
  );
  useEffect(() => {
    load();
  }, [load]);

  const writing = data ? data.pupils.filter((p) => p.status === "pending").length : 0;
  useEffect(() => {
    if (!writing) return undefined;
    const timer = setInterval(load, POLL_MS);
    return () => clearInterval(timer);
  }, [writing, load]);

  const generate = async () => {
    setBusy(true);
    try {
      await teacherApi.generateAdvice(examId);
      await load();
    } catch (err) {
      setError(getErrorMessage(err, t("Không thực hiện được.")));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card card-pad">
      <h3 className="tc-h3">{t("Gợi ý cho từng em")}</h3>
      <p className="tc-muted">
        {t("Gợi ý để thầy/cô tham khảo, dựa trên lần làm đầu tiên của bài này. Bài không đo đọc thành tiếng, viết chữ và thái độ học tập. Học sinh và phụ huynh không thấy phần này.")}
      </p>
      <details className="tc-muted">
        <summary>{t("Tiêu chí nhận xét")}</summary>
        <ul>
          <li>{t("Mức đạt của từng yêu cầu: dưới 50% số điểm là cần hỗ trợ, 50–79% là đang tiến bộ, từ 80% là đã vững.")}</li>
          <li>{t("Mức thấp nhất em chưa vững quyết định cách giúp: Mức 1 dạy lại bằng đồ vật và tranh, Mức 2 luyện thêm, Mức 3 tập vận dụng.")}</li>
          <li>{t("Câu bỏ trống được xét riêng với câu làm sai.")}</li>
          <li>{t("Tiến bộ được so với các bài trước của chính em, không so với bạn.")}</li>
          <li>{t("Chỉ có một câu hoặc bài bỏ trống nhiều thì ghi cần kiểm tra thêm, không kết luận.")}</li>
        </ul>
      </details>
      {error && <p className="note note--err">{error}</p>}
      {!data && !error && <p className="tc-muted">{t("Đang tải…")}</p>}
      {data && data.missing > 0 && (
        <div className="actions tc-actions-left">
          <button type="button" className="btn" disabled={busy} onClick={generate}>
            {t("Tạo gợi ý cho {n} bài đã chấm", { n: data.missing })}
          </button>
        </div>
      )}
      {writing > 0 && <p className="tc-muted">{t("AI đang viết lại lời nhận xét cho {n} em. Bản theo tiêu chí đã xem được ngay.", { n: writing })}</p>}
      {data && !data.pupils.length && !data.missing && <p className="tc-muted">{t("Chưa có em nào làm bài.")}</p>}
      {data?.pupils.map((p) => (
        <details key={p.student_id} className="tc-advice">
          <summary>
            <span>
              {p.avatar} <b>{p.name}</b> · {t("{score} điểm", { score: fmt(p.score) })}
            </span>
            <span className={`badge${NEED[p.need][1] ? ` badge--${NEED[p.need][1]}` : ""}`}>{t(NEED[p.need][0])}</span>
            {p.new && <span className="badge badge--ok">{t("Mới")}</span>}
          </summary>
          <p>{p.text}</p>
          <p className="tc-muted">{p.source === "ai" ? t("Lời nhận xét do AI viết từ kết quả theo tiêu chí") : t("Lời nhận xét theo tiêu chí")}</p>
          {p.priorities.map((x, i) => (
            <Step key={x.outcome} item={x} title={t("Ưu tiên {n}: {status}", { n: i + 1, status: t(STATUS_NAMES[x.status]) })} />
          ))}
          {p.extension && <Step item={p.extension} title={t("Hoạt động nâng cao")} />}
          {p.more > 0 && <p className="tc-muted">{t("Còn {n} yêu cầu khác chưa vững, nên làm sau hai ưu tiên trên.", { n: p.more })}</p>}
          {p.recheck && (
            <p>
              <b>{t("Kiểm tra lại:")}</b> {p.recheck}
            </p>
          )}
        </details>
      ))}
    </div>
  );
}
