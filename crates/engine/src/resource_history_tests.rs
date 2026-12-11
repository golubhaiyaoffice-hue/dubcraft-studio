use super::*;

#[test]
fn native_history_refuses_a_failed_resource_restore_without_popping_the_step() {
    let mut session = Session::default();
    Arc::make_mut(&mut session.project).prepare_version = Some("before".into());
    session.edit("Prepare correction", |project, _| {
        project.prepare_version = Some("after".into());
        Ok(())
    }).unwrap();
    session.resource_restore = Some(Arc::new(|_, _| Err(EngineError::Other("The resource is busy.".into()))));
    assert_eq!(session.undo(), None);
    assert_eq!(session.project.prepare_version.as_deref(), Some("after"));
    assert_eq!(session.history.undo.len(), 1);
    assert!(!session.history.can_redo());
    session.resource_restore = Some(Arc::new(|_, _| Ok(())));
    assert_eq!(session.undo().as_deref(), Some("Prepare correction"));
    assert_eq!(session.project.prepare_version.as_deref(), Some("before"));
    assert_eq!(session.redo().as_deref(), Some("Prepare correction"));
    assert_eq!(session.project.prepare_version.as_deref(), Some("after"));
}
