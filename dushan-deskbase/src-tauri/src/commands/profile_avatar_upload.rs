use super::{AppState, ProfileAvatarUploadInput, ProfileWriteResult};
use deskbase_backend::MAX_AVATAR_BYTES;
use deskbase_desktop::picked_files::{FilePurpose, PickedFileStore};
use deskbase_framework::{
    actor::Actor,
    error::{AppError, INPUT_INVALID, INTERNAL_UNEXPECTED, IpcError},
    file::MISSING,
    ipc,
};
use std::{fs::File, io::Read, path::PathBuf};

fn read_bounded_avatar(path: PathBuf) -> Result<Vec<u8>, AppError> {
    if path.file_name().is_none() {
        return Err(AppError::new(INPUT_INVALID).with_param("path", "file"));
    }
    let file = File::open(&path).map_err(|error| {
        if error.kind() == std::io::ErrorKind::NotFound {
            AppError::new(MISSING)
        } else if std::fs::metadata(&path).is_ok_and(|meta| !meta.is_file()) {
            AppError::new(INPUT_INVALID).with_param("path", "file")
        } else {
            AppError::new(INTERNAL_UNEXPECTED)
        }
    })?;
    let metadata = file
        .metadata()
        .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?;
    if !metadata.is_file() {
        return Err(AppError::new(INPUT_INVALID).with_param("path", "file"));
    }
    let limit = (MAX_AVATAR_BYTES + 1) as u64;
    let mut bytes = Vec::new();
    file.take(limit)
        .read_to_end(&mut bytes)
        .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?;
    Ok(bytes)
}

async fn read_picked_avatar(
    picked_files: &PickedFileStore,
    actor: Actor,
    file_token: &str,
) -> Result<Vec<u8>, AppError> {
    let selected = picked_files.take(file_token, actor, FilePurpose::Store, None)?;
    tokio::task::spawn_blocking(move || read_bounded_avatar(selected.path))
        .await
        .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?
}

#[tauri::command]
pub async fn profile_avatar_upload(
    state: tauri::State<'_, AppState>,
    input: ProfileAvatarUploadInput,
) -> Result<ProfileWriteResult, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_avatar_upload),
        |state| async move {
            state.profile.verify_session_id(&input.session_id)?;
            let bytes = read_picked_avatar(
                &state.picked_files,
                state.execution.actor,
                &input.file_token,
            )
            .await?;
            state
                .profile
                .upload_avatar(&state.execution, &input.session_id, bytes)
                .await
        },
    )
    .await
}

#[cfg(test)]
mod tests {
    use super::*;
    use deskbase_backend::{FILE_SIZE_EXCEEDED, validate_avatar_bytes};
    use deskbase_desktop::picked_files::FILE_TOKEN_INVALID;
    use deskbase_framework::id::Id;
    use std::fs;

    const TINY_PNG: &[u8] = &[
        0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, b'I', b'H', b'D',
        b'R', 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x06, 0x00, 0x00, 0x00, 0x1F,
        0x15, 0xC4, 0x89,
    ];

    #[test]
    fn read_bounded_avatar_truncates_oversized_file_and_is_rejected_by_validator() {
        let root = crate::boot::tests::root();
        let oversized_path = root.path().join("oversized.png");
        let mut oversized = Vec::with_capacity(MAX_AVATAR_BYTES + 4096);
        oversized.extend_from_slice(TINY_PNG);
        oversized.resize(MAX_AVATAR_BYTES + 4096, 0);
        fs::write(&oversized_path, &oversized).unwrap();

        let bytes = read_bounded_avatar(oversized_path).unwrap();
        assert_eq!(bytes.len(), MAX_AVATAR_BYTES + 1);
        assert_eq!(
            validate_avatar_bytes(&bytes).unwrap_err().code(),
            FILE_SIZE_EXCEEDED
        );

        let normal_path = root.path().join("normal.png");
        fs::write(&normal_path, TINY_PNG).unwrap();
        let normal_bytes = read_bounded_avatar(normal_path).unwrap();
        assert_eq!(normal_bytes, TINY_PNG);
        assert_eq!(validate_avatar_bytes(&normal_bytes).unwrap(), "image/png");
    }

    #[test]
    fn read_bounded_avatar_rejects_non_regular_files() {
        let root = crate::boot::tests::root();
        let dir_path = root.path().join("folder.png");
        fs::create_dir(&dir_path).unwrap();

        let dir_err = read_bounded_avatar(dir_path).unwrap_err();
        assert_eq!(dir_err.code(), INPUT_INVALID);
        assert_eq!(
            dir_err.params().get("path").map(String::as_str),
            Some("file")
        );

        #[cfg(windows)]
        {
            let device_err = read_bounded_avatar(PathBuf::from(r"\\.\NUL")).unwrap_err();
            assert_eq!(device_err.code(), INPUT_INVALID);
            assert_eq!(
                device_err.params().get("path").map(String::as_str),
                Some("file")
            );
        }

        #[cfg(unix)]
        {
            let device_err = read_bounded_avatar(PathBuf::from("/dev/null")).unwrap_err();
            assert_eq!(device_err.code(), INPUT_INVALID);
            assert_eq!(
                device_err.params().get("path").map(String::as_str),
                Some("file")
            );
        }

        let missing_err = read_bounded_avatar(root.path().join("missing.png")).unwrap_err();
        assert_eq!(missing_err.code(), MISSING);
    }

    #[tokio::test]
    async fn read_picked_avatar_consumes_file_token_once() {
        let root = crate::boot::tests::root();
        let avatar_path = root.path().join("avatar.png");
        fs::write(&avatar_path, TINY_PNG).unwrap();

        let store = PickedFileStore::default();
        let actor = Actor::User(Id::new());
        let picked = store
            .insert(actor, FilePurpose::Store, avatar_path, &["png".into()])
            .unwrap();

        let bytes = read_picked_avatar(&store, actor, &picked.token)
            .await
            .unwrap();
        assert_eq!(bytes, TINY_PNG);

        let reused = read_picked_avatar(&store, actor, &picked.token)
            .await
            .unwrap_err();
        assert_eq!(reused.code(), FILE_TOKEN_INVALID);

        let dir_path = root.path().join("bad-dir.png");
        fs::create_dir(&dir_path).unwrap();
        let failing_pick = store
            .insert(actor, FilePurpose::Store, dir_path, &["png".into()])
            .unwrap();
        let first_err = read_picked_avatar(&store, actor, &failing_pick.token)
            .await
            .unwrap_err();
        assert_eq!(first_err.code(), INPUT_INVALID);

        let second_err = read_picked_avatar(&store, actor, &failing_pick.token)
            .await
            .unwrap_err();
        assert_eq!(second_err.code(), FILE_TOKEN_INVALID);
    }
}
