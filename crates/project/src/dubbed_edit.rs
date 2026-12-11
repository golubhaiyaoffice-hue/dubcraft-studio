use std::collections::{BTreeMap, BTreeSet};

use filmcraft_time::Tick;
use serde::{Deserialize, Serialize};

use crate::{ClipId, ItemId, Marker, TrackId, TrackItem};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum DubbedSource {
    Picture,
    Original,
    Vocals,
    Background,
}

/// Exact managed clip state used to check whether a later automatic edit is safe.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ManagedClip {
    pub track: TrackId,
    pub clip: TrackItem,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct AppliedFit {
    #[serde(default)]
    pub total: usize,
    pub before: Vec<ManagedClip>,
    pub after: Vec<ManagedClip>,
    pub markers: Vec<Marker>,
}

/// Placement receipts in the native Dubbed edit. Missing clips are deliberate until the user
/// explicitly places them again. Review projections do not own these receipts.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct DubbedEdit {
    pub sequence: ItemId,
    pub source_media: ItemId,
    pub sources: BTreeMap<ClipId, DubbedSource>,
    pub stem_tracks: [TrackId; 2],
    pub stems_placed: [bool; 2],
    pub placed_dialogue: BTreeSet<String>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub dialogue_clips: BTreeMap<String, ClipId>,
    #[serde(default)]
    pub dialogue_tracks: BTreeSet<TrackId>,
    pub cuts: Option<Vec<Tick>>,
    pub legacy: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub cut_clips: Vec<ManagedClip>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fit: Option<AppliedFit>,
}
