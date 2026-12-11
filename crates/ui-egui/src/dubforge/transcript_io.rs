use std::path::PathBuf;

use serde_json::{Value, json};

#[derive(Clone, Copy)]
pub(super) enum Format {
    Plain,
    Timed,
    Srt,
    Json,
}

pub(super) const ACTIONS: [(&str, &str, Format, bool); 6] = [
    ("copy-text", "Copy plain transcript", Format::Plain, true),
    ("copy-timed", "Copy timed transcript", Format::Timed, true),
    ("copy-json", "Copy JSON", Format::Json, true),
    ("export-txt", "Export TXT…", Format::Plain, false),
    ("export-srt", "Export SRT…", Format::Srt, false),
    ("export-json", "Export JSON…", Format::Json, false),
];

pub(super) fn stamp(seconds: f64, separator: char) -> String {
    let ms = (seconds.max(0.) * 1000.).round() as u64;
    format!("{:02}:{:02}:{:02}{separator}{:03}", ms / 3_600_000, ms / 60_000 % 60, ms / 1000 % 60, ms % 1000)
}

pub(super) fn render(lines: &[Value], language: Option<&str>, format: Format) -> String {
    let text = |row: &Value| row.get("source_text").or_else(|| row.get("text")).cloned().unwrap_or(Value::Null);
    let speaker = |row: &Value| row["speaker_ref"].as_str().or_else(|| row["speaker"].as_str().or_else(|| row["speaker_id"].as_str())).map(str::to_owned);
    if matches!(format, Format::Json) {
        let segments: Vec<Value> = lines
            .iter()
            .map(|row| {
                let mut segment = json!({"start":row["start"], "end":row["end"], "text":text(row)});
                for field in ["line_id", "id", "speaker_ref", "speaker", "raw_speaker_ref", "speaker_name", "speaker_id"] {
                    if let Some(value) = row.get(field).filter(|value| !value.is_null()) {
                        segment[field] = value.clone();
                    }
                }
                segment
            })
            .collect();
        return serde_json::to_string_pretty(&json!({"language":language, "segments":segments})).unwrap_or_default();
    }
    let mut output = Vec::with_capacity(lines.len());
    for row in lines {
        let value = text(row);
        let Some(value) = value.as_str().filter(|text| !text.trim().is_empty()) else { continue };
        if matches!(format, Format::Plain) {
            output.push(value.to_owned());
            continue;
        }
        let Some((start, end)) = row["start"].as_f64().zip(row["end"].as_f64()).filter(|(a, b)| b > a) else { continue };
        match format {
            Format::Srt => output.push(format!("{}\n{} --> {}\n{value}\n", output.len() + 1, stamp(start, ','), stamp(end, ','))),
            Format::Timed => {
                let name = speaker(row).map_or_else(String::new, |speaker| format!(" {speaker}:"));
                output.push(format!("{} --> {}{name} {value}", stamp(start, '.'), stamp(end, '.')));
            }
            _ => unreachable!(),
        }
    }
    output.join("\n")
}

pub(super) fn save(name: &str, format: Format, text: &str) -> Result<Option<PathBuf>, String> {
    let extension = match format {
        Format::Plain | Format::Timed => "txt",
        Format::Json => "json",
        Format::Srt => "srt",
    };
    let Some(mut path) =
        rfd::FileDialog::new().add_filter(extension.to_ascii_uppercase(), &[extension]).set_file_name(format!("{name}.{extension}")).save_file()
    else {
        return Ok(None);
    };
    if path.extension().is_none() {
        path.set_extension(extension);
    }
    std::fs::write(&path, text).map_err(|error| format!("Could not save transcript to {}. {error}", path.display()))?;
    Ok(Some(path))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exports_edited_source_with_unicode_and_absolute_timestamps() {
        let lines = [json!({"line_id":"L000001","start":3661.005,"end":3663.5,"source_text":"नमस्ते","speaker_ref":"S1"})];
        assert_eq!(render(&lines, Some("hi"), Format::Plain), "नमस्ते");
        assert!(render(&lines, Some("hi"), Format::Timed).contains("01:01:01.005 --> 01:01:03.500 S1: नमस्ते"));
        assert_eq!(render(&lines, Some("hi"), Format::Srt), "1\n01:01:01,005 --> 01:01:03,500\nनमस्ते\n");
        let json: Value = serde_json::from_str(&render(&lines, Some("hi"), Format::Json)).unwrap();
        assert_eq!(json["language"], "hi");
        assert_eq!(json["segments"][0]["speaker_ref"], "S1");
        assert_eq!(json["segments"][0]["text"], "नमस्ते");
    }
}
