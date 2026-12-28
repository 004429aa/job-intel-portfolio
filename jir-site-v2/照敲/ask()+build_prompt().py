"ask()"
@app.post("/knowledge/ask", response_model=AskResponse)
def ask(ask_in: AskIn):
    # ① 检索
    hits = _search_hits(ask_in.question, ask_in.top_k, ask_in.score_threshold)

    # ② 检索不过阈值 → 不调 LLM，直接拒答（省钱、防编造，拒答也不需要 key）
    if not hits:
        return {"question": ask_in.question, "answer_type": "refusal",
                "answer": REFUSAL_TEXT, "sources": []}

    # ③ 有资料才调 LLM：没 key 明确报 503
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise HTTPException(status_code=503, detail="请先设置环境变量 DEEPSEEK_API_KEY")
    answer = ask_llm(build_prompt(ask_in.question, hits))
    return {"question": ask_in.question, "answer_type": "answered",
            "answer": answer, "sources": hits}

"build_prompt()"
def build_prompt(question: str, hits: list[dict]) -> list[dict]:
    causes = jir_db.query(
        """SELECT knowledge_id, cause_no, cause_text, action_text,
                  cause_basis, action_basis FROM knowledge_causes
           WHERE knowledge_id IN (%s) ORDER BY knowledge_id, cause_no"""
        % ",".join("?" * len(hits)),
        tuple(h["knowledge_id"] for h in hits),
    )
    causes_by_kid: dict[int, list] = {}
    for c in causes:
        causes_by_kid.setdefault(c["knowledge_id"], []).append(c)

    lines = []
    for h in hits:
        cs = causes_by_kid.get(h["knowledge_id"], [])
        parts = [f"[{h['knowledge_id']}] 报警 {h['alarm_code']} {h['alarm_title']}"]
        cause_text = "；".join(f"{c['cause_text']}（{c['cause_basis']}）" for c in cs)
        action_text = "；".join(f"{c['action_text']}（{c['action_basis']}）" for c in cs)
        parts.append(f"原因：{cause_text or '资料未列'}")
        parts.append(f"处理：{action_text or '资料未列'}")
        parts.append(f"出处：{h['source']['title']} {h['source']['doc_no']}，"
                     f"{h['source']['locator']}")
        lines.append("\n".join(parts))
    material = "\n\n".join(lines)

    system = ("你是设备维修知识助手。只依据下面的资料回答用户问题；"
              "引用资料时必须带[编号]，编号只能用资料里给出的；"
              "资料里标注了'整理'的内容要说明是整理的排查建议、不是厂商原文；"
              "资料里没有的信息，明确回答资料里没有，不要编造。")
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": f"【知识库资料】\n{material}\n\n【用户问题】\n{question}"},
    ]