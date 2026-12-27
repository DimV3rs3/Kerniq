//! Build the Kerniq web-installer MSI. The package does not contain the source.
//! On launch it runs scripts/packaging/web_install.vbs, which clones the repository.

use std::env;
use std::fs::{self, File};
use std::io::{self, Cursor, Read};
use std::process::ExitCode;

use msi::{Column, Insert, Package, PackageType, Value};
use uuid::Uuid;

fn col_id(name: &str, len: usize) -> Column {
    Column::build(name).primary_key().id_string(len)
}

fn main() -> ExitCode {
    let mut args = env::args().skip(1);
    let vbs_path = args.next().unwrap_or_else(|| "web_install.vbs".to_string());
    let out_path = args.next().unwrap_or_else(|| "Kerniq-Setup-Windows.msi".to_string());
    match build(&vbs_path, &out_path) {
        Ok(()) => {
            println!("wrote {out_path}");
            ExitCode::SUCCESS
        }
        Err(err) => {
            eprintln!("msi: {err}");
            ExitCode::from(1)
        }
    }
}

fn build(vbs_path: &str, out_path: &str) -> io::Result<()> {
    let mut script = String::new();
    File::open(vbs_path)?.read_to_string(&mut script)?;
    let cursor = Cursor::new(Vec::<u8>::new());
    let mut package = Package::create(PackageType::Installer, cursor).map_err(io::Error::other)?;
    let summary = package.summary_info_mut();
    summary.set_title("Kerniq Setup".to_string());
    summary.set_author("DimVerse".to_string());
    summary.set_creating_application("Kerniq".to_string());
    summary.set_arch("Intel;1033".to_string());
    summary.set_uuid(Uuid::parse_str("d4e8a1c0-7b32-4f6a-9c15-0a2b6e8d4f10").expect("uuid"));

    package
        .create_table(
            "Property",
            vec![
                col_id("Property", 72),
                Column::build("Value").text_string(0),
            ],
        )
        .and_then(|_| {
            package.create_table(
                "Directory",
                vec![
                    col_id("Directory", 72),
                    Column::build("Directory_Parent").nullable().id_string(72),
                    Column::build("DefaultDir").string(255),
                ],
            )
        })
        .and_then(|_| {
            package.create_table(
                "Component",
                vec![
                    col_id("Component", 72),
                    Column::build("ComponentId").nullable().string(38),
                    Column::build("Directory_").id_string(72),
                    Column::build("Attributes").int16(),
                    Column::build("Condition").nullable().string(255),
                    Column::build("KeyPath").nullable().id_string(72),
                ],
            )
        })
        .and_then(|_| {
            package.create_table(
                "Feature",
                vec![
                    col_id("Feature", 38),
                    Column::build("Feature_Parent").nullable().id_string(38),
                    Column::build("Title").nullable().text_string(64),
                    Column::build("Description").nullable().text_string(255),
                    Column::build("Display").nullable().int16(),
                    Column::build("Level").int16(),
                    Column::build("Directory_").nullable().id_string(72),
                    Column::build("Attributes").int16(),
                ],
            )
        })
        .and_then(|_| {
            package.create_table(
                "FeatureComponents",
                vec![
                    Column::build("Feature_").primary_key().id_string(38),
                    Column::build("Component_").primary_key().id_string(72),
                ],
            )
        })
        .and_then(|_| {
            package.create_table(
                "Registry",
                vec![
                    col_id("Registry", 72),
                    Column::build("Root").int16(),
                    Column::build("Key").string(255),
                    Column::build("Name").nullable().formatted_string(255),
                    Column::build("Value").nullable().formatted_string(0),
                    Column::build("Component_").id_string(72),
                ],
            )
        })
        .and_then(|_| {
            package.create_table(
                "Media",
                vec![
                    Column::build("DiskId").primary_key().int16(),
                    Column::build("LastSequence").int16(),
                    Column::build("DiskPrompt").nullable().text_string(64),
                    Column::build("Cabinet").nullable().string(255),
                    Column::build("VolumeLabel").nullable().text_string(32),
                    Column::build("Source").nullable().string(72),
                ],
            )
        })
        .and_then(|_| {
            package.create_table(
                "CustomAction",
                vec![
                    col_id("Action", 72),
                    Column::build("Type").int16(),
                    Column::build("Source").nullable().formatted_string(72),
                    Column::build("Target").nullable().formatted_string(0),
                    Column::build("ExtendedType").nullable().int32(),
                ],
            )
        })
        .and_then(|_| {
            package.create_table(
                "InstallExecuteSequence",
                vec![
                    col_id("Action", 72),
                    Column::build("Condition").nullable().string(255),
                    Column::build("Sequence").nullable().int16(),
                ],
            )
        })
        .and_then(|_| {
            package.create_table(
                "InstallUISequence",
                vec![
                    col_id("Action", 72),
                    Column::build("Condition").nullable().string(255),
                    Column::build("Sequence").nullable().int16(),
                ],
            )
        })
        .map_err(io::Error::other)?;

    let properties = [
        ("ProductName", "Kerniq"),
        ("ProductVersion", "0.1.12"),
        ("Manufacturer", "DimVerse"),
        ("ProductCode", "{A7C3E1B2-4F19-4C0A-9B6E-2D5A8F0C1E11}"),
        ("UpgradeCode", "{B8D4F2C3-5A20-4D1B-8C7F-3E6B9A1D2F22}"),
        ("ProductLanguage", "1033"),
        ("ALLUSERS", "2"),
        ("MSIINSTALLPERUSER", "1"),
        ("ARPSYSTEMCOMPONENT", "1"),
    ];
    for (key, value) in properties {
        insert(&mut package, "Property", &[Value::from(key), Value::from(value)])?;
    }
    insert(
        &mut package,
        "Directory",
        &[Value::from("TARGETDIR"), Value::Null, Value::from("SourceDir")],
    )?;
    insert(
        &mut package,
        "Component",
        &[
            Value::from("SetupMarker"),
            Value::from("{C9E503D4-6B31-4E2C-9D80-4F7C0B2E3044}"),
            Value::from("TARGETDIR"),
            Value::Int(4),
            Value::Null,
            Value::from("SetupInstalled"),
        ],
    )?;
    insert(
        &mut package,
        "Feature",
        &[
            Value::from("Main"),
            Value::Null,
            Value::from("Kerniq"),
            Value::from("Web installer. The repository is cloned into a folder you choose."),
            Value::Int(1),
            Value::Int(1),
            Value::from("TARGETDIR"),
            Value::Int(0),
        ],
    )?;
    insert(
        &mut package,
        "FeatureComponents",
        &[Value::from("Main"), Value::from("SetupMarker")],
    )?;
    insert(
        &mut package,
        "Registry",
        &[
            Value::from("SetupInstalled"),
            Value::Int(1),
            Value::from("Software\\Kerniq\\Setup"),
            Value::from("Installed"),
            Value::from("1"),
            Value::from("SetupMarker"),
        ],
    )?;
    insert(
        &mut package,
        "Media",
        &[
            Value::Int(1),
            Value::Int(0),
            Value::Null,
            Value::Null,
            Value::Null,
            Value::Null,
        ],
    )?;
    insert(
        &mut package,
        "CustomAction",
        &[
            Value::from("WebInstall"),
            Value::Int(38),
            Value::Null,
            Value::from(script),
            Value::Null,
        ],
    )?;

    let execute = [
        ("CostInitialize", "", 800),
        ("FileCost", "", 900),
        ("CostFinalize", "", 1000),
        ("InstallValidate", "", 1400),
        ("WebInstall", "NOT Installed", 1450),
        ("InstallInitialize", "", 1500),
        ("ProcessComponents", "", 1600),
        ("UnpublishFeatures", "", 1800),
        ("RemoveRegistryValues", "", 2600),
        ("WriteRegistryValues", "", 5000),
        ("RegisterProduct", "", 6100),
        ("PublishFeatures", "", 6300),
        ("PublishProduct", "", 6400),
        ("InstallFinalize", "", 6600),
    ];
    for (action, condition, sequence) in execute {
        insert(
            &mut package,
            "InstallExecuteSequence",
            &[
                Value::from(action),
                if condition.is_empty() { Value::Null } else { Value::from(condition) },
                Value::Int(sequence),
            ],
        )?;
    }
    for (action, sequence) in [("CostInitialize", 800), ("FileCost", 900), ("CostFinalize", 1000), ("ExecuteAction", 1300)] {
        insert(
            &mut package,
            "InstallUISequence",
            &[Value::from(action), Value::Null, Value::Int(sequence)],
        )?;
    }

    package.flush().map_err(io::Error::other)?;
    let cursor = package.into_inner().map_err(io::Error::other)?;
    fs::write(out_path, cursor.into_inner())?;
    Ok(())
}

fn insert(package: &mut Package<Cursor<Vec<u8>>>, table: &str, values: &[Value]) -> io::Result<()> {
    let query = Insert::into(table).row(values.to_vec());
    package.insert_rows(query).map_err(io::Error::other)
}
