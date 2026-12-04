//! Deterministic catalog logic informed by the `craft-fonts` crate; no upstream UI shell is
//! included, and Blender's native interface remains intact. Font binaries are separate assets:
//! retain each selected face's OFL-1.1 license, attribution, and reserved-name conditions.

use serde::{Deserialize, Serialize};
use std::path::PathBuf;

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct FontFace {
    pub family: String,
    pub style: String,
    pub path: PathBuf,
    pub postscript_name: Option<String>,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct FontCatalog {
    faces: Vec<FontFace>,
}

impl FontCatalog {
    pub fn from_faces(mut faces: Vec<FontFace>) -> Self {
        faces.sort_by(|left, right| {
            left.family
                .to_lowercase()
                .cmp(&right.family.to_lowercase())
                .then_with(|| left.style.to_lowercase().cmp(&right.style.to_lowercase()))
                .then_with(|| left.path.cmp(&right.path))
        });
        faces.dedup_by(|left, right| {
            left.family.eq_ignore_ascii_case(&right.family)
                && left.style.eq_ignore_ascii_case(&right.style)
                && left.path == right.path
        });
        Self { faces }
    }

    pub fn faces(&self) -> &[FontFace] {
        &self.faces
    }

    pub fn find_family(&self, family: &str) -> impl Iterator<Item = &FontFace> {
        self.faces
            .iter()
            .filter(move |face| face.family.eq_ignore_ascii_case(family))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn catalog_order_and_deduplication_are_stable() {
        let regular = FontFace {
            family: "Studio Sans".into(),
            style: "Regular".into(),
            path: "fonts/regular.otf".into(),
            postscript_name: None,
        };
        let catalog = FontCatalog::from_faces(vec![regular.clone(), regular.clone()]);
        assert_eq!(catalog.faces(), &[regular]);
        assert_eq!(catalog.find_family("studio sans").count(), 1);
    }
}
