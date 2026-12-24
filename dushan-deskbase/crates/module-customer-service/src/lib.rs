//! 当前会员的客服窗口。订阅、查询和写入共享同一个可撤销的窗口标识。
use std::sync::{Arc, Mutex, MutexGuard};

pub use deskbase_backend::chat::ChatHint;
use deskbase_backend::{BackendClient, PROTOCOL_INVALID, SESSION_EXPIRED};
use deskbase_framework::{
    actor::{Actor, ExecutionContext},
    error::{AppError, ErrorCode, INPUT_INVALID, INTERNAL_UNEXPECTED},
    id::Id,
    module::{Module, ModuleContext, ModuleDeclaration, ModuleFuture},
    stream::Stream,
};
use reqwest::Method;
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use tokio_util::sync::CancellationToken;
use ts_rs::TS;

const AUTH_REJECTED: ErrorCode = ErrorCode::new("customerservice.send.auth_rejected");
const NOT_SENT: ErrorCode = ErrorCode::new("customerservice.send.not_sent");

/// 模块元数据声明：依赖 `account` 与 `server`，无本地表和本地权限。
pub const DECLARATION: ModuleDeclaration = ModuleDeclaration {
    id: "customerservice",
    version: env!("CARGO_PKG_VERSION"),
    dependencies: &["account", "server"],
    required_capabilities: &[],
    core: false,
    migrations: &[],
    error_codes: &[NOT_SENT, AUTH_REJECTED],
    permissions: &[],
    dictionaries: &[],
    params: &[],
    file_purposes: &[],
    job_kinds: &[],
    schedules: &[],
    message_keys: &[],
};

pub struct CustomerService {
    backend: Arc<BackendClient>,
    chat: Mutex<Option<Window>>,
}

impl Module for CustomerService {
    fn declaration(&self) -> &ModuleDeclaration {
        &DECLARATION
    }

    fn start<'a>(&'a self, _context: ModuleContext<'a>) -> ModuleFuture<'a> {
        Box::pin(async { Ok(()) })
    }

    fn stop(&self) -> ModuleFuture<'_> {
        Box::pin(async { self.close_chat() })
    }
}

fn invalid(path: &'static str) -> AppError {
    AppError::new(INPUT_INVALID).with_param("path", path)
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ChatWatchInput {
    pub session_id: String,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ChatScope {
    session_id: String,
    stream_id: Id,
}

struct Window {
    owner: Id,
    session: u64,
    stream: Id,
    cancel: CancellationToken,
}

#[derive(Serialize, Deserialize, TS)]
#[serde(
    tag = "state",
    rename_all = "camelCase",
    rename_all_fields = "camelCase",
    deny_unknown_fields
)]
pub enum ChatCurrent {
    Waiting {
        conversation_id: String,
        version: i32,
        round_no: i32,
        last_seq: String,
        ahead_count: u32,
        has_online_agent: bool,
    },
    Serving {
        conversation_id: String,
        version: i32,
        round_no: i32,
        last_seq: String,
        agent_name: String,
    },
    Ended {
        conversation_id: String,
        version: i32,
        round_no: i32,
        last_seq: String,
    },
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ChatHistoryInput {
    scope: ChatScope,
    conversation_id: String,
    before_seq: Option<String>,
    after_seq: Option<String>,
}

#[derive(Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub enum ChatEvent {
    Enter,
    Reenter,
    Claim,
    Auto,
    Transfer,
    End,
    Requeue,
}

#[derive(Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub enum ChatSender {
    Admin,
    Member,
}

#[derive(Serialize, Deserialize, TS)]
#[serde(
    tag = "kind",
    rename_all = "camelCase",
    rename_all_fields = "camelCase",
    deny_unknown_fields
)]
pub enum ChatItem {
    Text {
        id: String,
        seq: String,
        created_at: String,
        sender_domain: ChatSender,
        sender_name: Option<String>,
        text: String,
    },
    System {
        id: String,
        seq: String,
        created_at: String,
        event_type: ChatEvent,
        round_no: i32,
        from_name: Option<String>,
        to_name: Option<String>,
    },
}

#[derive(Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ChatHistory {
    version: i32,
    last_seq: String,
    items: Vec<ChatItem>,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ChatSendInput {
    scope: ChatScope,
    request_id: String,
    text: String,
    expected_version: i32,
    // 首轮或重新咨询调用 enter，不携带会话编号。
    conversation_id: Option<String>,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ChatResultInput {
    scope: ChatScope,
    request_id: String,
    enter: bool,
}

#[derive(Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ChatReceipt {
    message_id: String,
    conversation_id: String,
    seq: String,
    request_id: String,
    create_time: String,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Action {
    conversation_id: String,
    request_id: String,
    version: i32,
    action: String,
}

#[derive(Deserialize)]
struct Enter {
    #[serde(flatten)]
    action: Action,
    message: ChatReceipt,
}

fn protocol() -> AppError {
    AppError::new(PROTOCOL_INVALID)
}

fn positive(raw: &str) -> Result<i64, AppError> {
    let n = raw.parse::<i64>().map_err(|_| protocol())?;
    if n <= 0 || n.to_string() != raw {
        return Err(protocol());
    }
    Ok(n)
}

fn request_key(raw: &str) -> Result<(), AppError> {
    let id = uuid::Uuid::parse_str(raw).map_err(|_| invalid("requestId"))?;
    if id.get_version_num() != 4
        || id.get_variant() != uuid::Variant::RFC4122
        || id.to_string() != raw
    {
        return Err(invalid("requestId"));
    }
    Ok(())
}

impl Window {
    fn matches(&self, user: Id, session: u64, stream: Id) -> bool {
        self.owner == user
            && self.session == session
            && self.stream == stream
            && !self.cancel.is_cancelled()
    }
}

impl ChatReceipt {
    fn check(&self, key: &str, conversation: Option<&str>) -> Result<(), AppError> {
        positive(&self.message_id)?;
        positive(&self.seq)?;
        positive(&self.conversation_id)?;
        if key != self.request_id || conversation.is_some_and(|id| id != self.conversation_id) {
            return Err(protocol());
        }
        Ok(())
    }
}

impl Action {
    fn check(&self, key: &str, receipt: &ChatReceipt) -> Result<(), AppError> {
        if self.request_id != key
            || self.version <= 0
            || !matches!(self.action.as_str(), "enter" | "reenter")
        {
            return Err(protocol());
        }
        receipt.check(key, Some(&self.conversation_id))
    }
}

impl ChatHistoryInput {
    fn path(&self) -> Result<String, AppError> {
        positive(&self.conversation_id).map_err(|_| invalid("conversationId"))?;
        let mut path = format!(
            "/im/service/message/list?conversationId={}&limit=50",
            self.conversation_id
        );
        match (&self.before_seq, &self.after_seq) {
            (Some(raw), None) => path.push_str(&format!(
                "&beforeSeq={}",
                positive(raw).map_err(|_| invalid("beforeSeq"))?
            )),
            (None, Some(raw)) => {
                let after = if raw == "0" {
                    0
                } else {
                    positive(raw).map_err(|_| invalid("afterSeq"))?
                };
                path.push_str(&format!("&afterSeq={after}"));
            }
            (None, None) => (),
            (Some(_), Some(_)) => return Err(invalid("beforeSeq")),
        }
        Ok(path)
    }
}

impl ChatHistory {
    // C2 的三个方向均返回升序连续区间。不能跨越缺口推进水位。
    fn validate(&self, before: Option<&str>, after: Option<&str>) -> Result<(), AppError> {
        let last = positive(&self.last_seq)?;
        if self.version <= 0 || self.items.len() > 50 {
            return Err(protocol());
        }
        let high = match before {
            Some(cursor) => positive(cursor)? - 1,
            None => last,
        };
        let low = match after {
            Some("0") => 0,
            Some(cursor) => positive(cursor)?,
            None => (high - 50).max(0),
        };
        if high > last || high < low || (high - low).min(50) as usize != self.items.len() {
            return Err(protocol());
        }
        for (offset, item) in self.items.iter().enumerate() {
            let (id, seq) = match item {
                ChatItem::Text { id, seq, .. } => (id, seq),
                ChatItem::System {
                    id,
                    seq,
                    round_no,
                    event_type,
                    from_name,
                    to_name,
                    ..
                } => {
                    if *round_no <= 0
                        || (matches!(
                            event_type,
                            ChatEvent::Claim | ChatEvent::Auto | ChatEvent::Transfer
                        ) && to_name.is_none())
                        || (matches!(event_type, ChatEvent::Transfer) && from_name.is_none())
                    {
                        return Err(protocol());
                    }
                    (id, seq)
                }
            };
            positive(id)?;
            if positive(seq)? != low + offset as i64 + 1 {
                return Err(protocol());
            }
        }
        Ok(())
    }
}

impl CustomerService {
    pub fn new(backend: Arc<BackendClient>) -> Self {
        Self {
            backend,
            chat: Mutex::new(None),
        }
    }

    fn window(&self) -> Result<MutexGuard<'_, Option<Window>>, AppError> {
        self.chat
            .lock()
            .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))
    }

    pub fn close_chat(&self) -> Result<(), AppError> {
        if let Some(old) = self.window()?.take() {
            old.cancel.cancel();
        }
        Ok(())
    }

    pub fn bind_chat(
        &self,
        user: Id,
        input: ChatWatchInput,
        stream: &Stream<ChatHint>,
    ) -> Result<u64, AppError> {
        let id = BackendClient::parse_session_id(&input.session_id)?;
        self.backend.require_session(id)?;
        let next = Window {
            owner: user,
            session: id,
            stream: stream.id,
            cancel: stream.cancellation.clone(),
        };
        if let Some(old) = self.window()?.replace(next) {
            old.cancel.cancel();
        }
        Ok(id)
    }

    pub async fn watch_chat<F: Future<Output = Result<(), AppError>> + Send>(
        &self,
        id: u64,
        stream: &Stream<ChatHint>,
        notify: impl Fn(ChatHint) -> F + Sync,
    ) -> Result<(), AppError> {
        let mut end = self.backend.session_end(id)?;
        tokio::select! {
            biased;
            () = stream.cancellation.cancelled() => Ok(()),
            _ = end.changed() => Err(AppError::new(SESSION_EXPIRED)),
            result = async {
                self.backend.watch_chat(id, notify).await?;
                // 只结束实时重试，保留同一窗口的 HTTP 读写和会话失效监听。
                stream.progress(
                    None,
                    None,
                    None,
                    [("connection".into(), "failed".into())].into(),
                )?;
                stream.cancellation.cancelled().await;
                Ok(())
            } => result,
        }
    }

    async fn request<B: Serialize + Sync, T: DeserializeOwned>(
        &self,
        ctx: &ExecutionContext,
        scope: &ChatScope,
        method: Method,
        path: &str,
        body: Option<&B>,
    ) -> Result<T, AppError> {
        let id = BackendClient::parse_session_id(&scope.session_id)?;
        let Actor::User(user) = ctx.actor else {
            return Err(AppError::new(INTERNAL_UNEXPECTED));
        };
        let cancel = self
            .window()?
            .as_ref()
            .filter(|w| w.matches(user, id, scope.stream_id))
            .ok_or_else(|| AppError::new(SESSION_EXPIRED))?
            .cancel
            .clone();
        let mut end = self.backend.session_end(id)?;
        let writing = method == Method::POST;
        tokio::select! {
            biased;
            () = cancel.cancelled() => Err(AppError::new(SESSION_EXPIRED)),
            _ = end.changed() => Err(AppError::new(SESSION_EXPIRED)),
            response = self.backend.request_json_for_session::<_, T>(id, method, path, body) => {
                self.backend.require_session(id)?;
                if cancel.is_cancelled() {
                    return Err(AppError::new(SESSION_EXPIRED));
                }
                match response {
                    Err(error) if writing && deskbase_backend::error::request_not_sent(&error) => Err(AppError::new(NOT_SENT)),
                    Err(error) if writing && deskbase_backend::error::request_auth_rejected(&error) => Err(AppError::new(AUTH_REJECTED)),
                    result => result.map(|(_, data)| data),
                }
            }
        }
    }

    pub async fn chat_current(
        &self,
        ctx: &ExecutionContext,
        scope: ChatScope,
    ) -> Result<Option<ChatCurrent>, AppError> {
        let result = self
            .request::<(), Option<ChatCurrent>>(
                ctx,
                &scope,
                Method::GET,
                "/im/service/current",
                None,
            )
            .await?;
        if let Some(current) = &result {
            let (ChatCurrent::Waiting {
                conversation_id,
                last_seq,
                version,
                round_no,
                ..
            }
            | ChatCurrent::Serving {
                conversation_id,
                last_seq,
                version,
                round_no,
                ..
            }
            | ChatCurrent::Ended {
                conversation_id,
                last_seq,
                version,
                round_no,
            }) = current;
            positive(conversation_id)?;
            positive(last_seq)?;
            if *version <= 0 || *round_no <= 0 {
                return Err(protocol());
            }
        }
        Ok(result)
    }

    pub async fn chat_history(
        &self,
        ctx: &ExecutionContext,
        input: ChatHistoryInput,
    ) -> Result<ChatHistory, AppError> {
        let page = self
            .request::<(), ChatHistory>(ctx, &input.scope, Method::GET, &input.path()?, None)
            .await?;
        page.validate(input.before_seq.as_deref(), input.after_seq.as_deref())?;
        Ok(page)
    }

    pub async fn chat_send(
        &self,
        ctx: &ExecutionContext,
        input: ChatSendInput,
    ) -> Result<ChatReceipt, AppError> {
        #[derive(Serialize)]
        #[serde(rename_all = "camelCase")]
        struct Body<'a> {
            #[serde(skip_serializing_if = "Option::is_none")]
            conversation_id: Option<&'a str>,
            expected_version: i32,
            request_id: &'a str,
            text: &'a str,
        }
        request_key(&input.request_id)?;
        if input.text.trim().is_empty()
            || input.text.contains('\0')
            || input.text.chars().count() > 2000
        {
            return Err(invalid("text"));
        }
        if input.expected_version < 0
            || (input.expected_version == 0 && input.conversation_id.is_some())
        {
            return Err(invalid("expectedVersion"));
        }
        let body = Body {
            conversation_id: input.conversation_id.as_deref(),
            expected_version: input.expected_version,
            request_id: &input.request_id,
            text: &input.text,
        };
        if let Some(id) = body.conversation_id {
            positive(id).map_err(|_| invalid("conversationId"))?;
            let receipt = self
                .request::<_, ChatReceipt>(
                    ctx,
                    &input.scope,
                    Method::POST,
                    "/im/service/message/send",
                    Some(&body),
                )
                .await?;
            receipt.check(body.request_id, Some(id))?;
            Ok(receipt)
        } else {
            let enter = self
                .request::<_, Enter>(
                    ctx,
                    &input.scope,
                    Method::POST,
                    "/im/service/enter",
                    Some(&body),
                )
                .await?;
            enter.action.check(body.request_id, &enter.message)?;
            Ok(enter.message)
        }
    }

    pub async fn chat_result(
        &self,
        ctx: &ExecutionContext,
        input: ChatResultInput,
    ) -> Result<Option<ChatReceipt>, AppError> {
        let key = &input.request_id;
        request_key(key)?;
        let action = if input.enter {
            let path = format!("/im/service/action-result?requestId={key}");
            let Some(action) = self
                .request::<(), Option<Action>>(ctx, &input.scope, Method::GET, &path, None)
                .await?
            else {
                return Ok(None);
            };
            Some(action)
        } else {
            None
        };
        let path = format!("/im/service/message/send-result?requestId={key}");
        let receipt = self
            .request::<(), Option<ChatReceipt>>(ctx, &input.scope, Method::GET, &path, None)
            .await?;
        if let Some(value) = &receipt {
            match action {
                Some(action) => action.check(key, value)?,
                None => value.check(key, None)?,
            }
        }
        Ok(receipt)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn chat_rejects_closed_window_other_owner_and_previous_login() {
        let window = Window {
            owner: Id::new(),
            session: 2,
            stream: Id::new(),
            cancel: CancellationToken::new(),
        };
        assert!(window.matches(window.owner, 2, window.stream));
        assert!(!window.matches(Id::new(), 2, window.stream));
        assert!(!window.matches(window.owner, 1, window.stream));
        assert!(!window.matches(window.owner, 2, Id::new()));
        window.cancel.cancel();
        assert!(!window.matches(window.owner, 2, window.stream));
    }

    #[test]
    fn handoffs_require_public_names_and_unknown_events_reject_the_page() {
        let read = |event: &str, from: Option<&str>, to: Option<&str>| {
            serde_json::from_value::<ChatHistory>(json!({
                "version": 3, "lastSeq": "1", "items": [{
                    "kind": "system", "id": "4", "seq": "1", "roundNo": 1,
                    "createdAt": "2026-12-20T08:00:00Z", "eventType": event,
                    "fromName": from, "toName": to
                }]
            }))
        };
        for (event, from) in [("auto", None), ("transfer", Some("Lin"))] {
            let page = read(event, from, Some("Zhou")).unwrap();
            page.validate(None, None).unwrap();
            assert_eq!(
                serde_json::to_value(page).unwrap()["items"][0]["eventType"],
                event
            );
            assert!(
                read(event, from, None)
                    .unwrap()
                    .validate(None, None)
                    .is_err()
            );
        }
        assert!(
            read("transfer", None, Some("Zhou"))
                .unwrap()
                .validate(None, None)
                .is_err()
        );
        assert!(read("unexpected", None, None).is_err());
    }

    #[test]
    fn chat_history_never_advances_over_missing_or_duplicate_items() {
        let page = |seqs: &[u64]| {
            let items:Vec<_>=seqs.iter().map(|n|json!({"kind":"text","id":(n+10).to_string(),"seq":n.to_string(),"createdAt":"2026-12-20T08:00:00Z","senderDomain":"member","senderName":null,"text":"test"})).collect();
            serde_json::from_value::<ChatHistory>(json!({"version":2,"lastSeq":"53","items":items}))
                .unwrap()
        };
        page(&(4..=53).collect::<Vec<_>>())
            .validate(None, None)
            .unwrap();
        page(&[1, 2, 3]).validate(Some("4"), None).unwrap();
        page(&[52, 53]).validate(None, Some("51")).unwrap();
        page(&[]).validate(None, Some("53")).unwrap();
        for seqs in [&[51, 53][..], &[52, 52], &[53], &[]] {
            assert!(page(seqs).validate(None, Some("51")).is_err());
        }
        assert!(page(&[1, 2]).validate(Some("4"), None).is_err());
    }

    #[test]
    fn chat_validates_wire_identifiers_and_receipts() {
        let key = uuid::Uuid::new_v4().to_string();
        request_key(&key).unwrap();
        assert!(request_key(&uuid::Uuid::nil().to_string()).is_err());
        assert!(
            request_key(
                "aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa"
                    .to_uppercase()
                    .as_str()
            )
            .is_err()
        );
        let receipt:ChatReceipt=serde_json::from_value(json!({"conversationId":"7","requestId":key,"seq":"3","messageId":"40","createTime":"2026-12-20T08:00:00Z"})).unwrap();
        assert!(receipt.check(&key, Some("8")).is_err());
        assert!(receipt.check("other", Some("7")).is_err());
        for bad in ["0", "1&limit=5", "01", "-1", "9223372036854775808"] {
            assert!(positive(bad).is_err());
        }
    }
}
