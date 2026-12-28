def _validate_create_args(args: dict) -> dict:
    device_id = args.get("device_id")
    if isinstance(device_id, bool) or not isinstance(device_id, int) or device_id < 1:
        raise ToolArgError("device_id 必须是正整数")
    if not jir_db.query("SELECT 1 FROM devices WHERE device_id = ?", (device_id,)):
        raise ToolArgError(f"设备 {device_id} 不存在")
    alarm = args.get("alarm_code")
    if not isinstance(alarm, str) or not re.fullmatch(r"[A-Z]{2}\d{4}", alarm.strip() or ""):
        raise ToolArgError("alarm_code 格式应为两位大写字母+4位数字，如 SV0430")
    desc = args.get("fault_desc")
    if not isinstance(desc, str) or not 2 <= len(desc.strip()) <= 500:
        raise ToolArgError("fault_desc 需要 2~500 字")
    prio = args.get("priority", "一般")
    if prio not in ("紧急", "一般", "低"):
        raise ToolArgError("priority 只能是 紧急/一般/低")
    return {"device_id": device_id, "alarm_code": alarm.strip(),
            "fault_desc": desc.strip(), "priority": prio}

def _run_tool(name: str, arguments_json: str, user: dict) -> dict:
    try:
        args = json.loads(arguments_json or "{}")
    except json.JSONDecodeError:
        raise ToolArgError("参数不是合法的 JSON 字符串") from None
    if not isinstance(args, dict):
        raise ToolArgError("参数必须是一个 JSON 对象")
    if name == "search_tickets":
        return {"tickets": _tool_search_tickets(args)}
    if name == "create_ticket":
        return _tool_create_draft(args, user)
    raise ToolArgError(f"未知工具 {name}")

@app.post("/agent/chat", response_model=AgentChatOut)
def agent_chat(body: AgentChatIn, user: dict = Depends(get_current_user)):
    messages = [{"role": "system", "content": AGENT_SYSTEM},
                {"role": "user", "content": body.message}]
    errors, found_tickets = [], []
    for _round in range(2):
        resp = agent_llm(messages)
        calls = resp["tool_calls"]
        if not calls:
            return {"type": "answer", "text": resp["content"],
                    "tickets": found_tickets, "errors": errors}
        # 助手消息含 tool_calls 原样回填
        messages.append({"role": "assistant", "content": resp["content"], "tool_calls": ...})
        draft = None
        for c in calls:
            try:
                result = _run_tool(c["name"], c["arguments"], user)
            except ToolArgError as e:
                errors.append(f"{c['name']}: {e}")
                result = {"error": str(e)}
            else:
                if "tickets" in result:
                    found_tickets += result["tickets"]
            messages.append({"role": "tool", "tool_call_id": c["id"],
                             "content": json.dumps(result, ensure_ascii=False)})
            if "draft" in result:
                draft = result["draft"]
        if draft:
            return {"type": "pending_confirm", "draft": draft}
    return {"type": "blocked", "errors": errors, "tickets": found_tickets}