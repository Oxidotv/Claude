import XCTest
@testable import ArgonIngestCore

final class SlotSuggesterTests: XCTestCase {
    let all: Set<String> = [
        "picture_proxy", "picture_dsm", "picture_textless", "picture_imf", "picture_dcp", "picture_hdr_sdr",
        "color_kit", "sound_dialogue", "sound_printmaster", "sound_stems", "sound_me", "sound_immersive",
        "sound_languages", "sound_ad", "subs", "docs_edl", "docs_cast_sheet", "docs_script", "docs_cue_sheet",
        "docs_credits", "docs_reports", "legal", "promo",
    ]

    func suggest(_ name: String, _ folders: [String] = []) -> (String?, String?) {
        let result = SlotSuggester.suggest(fileName: name, parentFolders: folders, availableSlots: all)
        return (result.slot, result.language)
    }

    func testSpecNames() {
        XCTAssertEqual(suggest("MIPELI-THEATRICAL-esMX-PM-51-L.wav").0, "sound_printmaster")
        XCTAssertEqual(suggest("MIPELI-THEATRICAL-xx-ME-51-Ls.wav").0, "sound_me")
        XCTAssertEqual(suggest("MIPELI-THEATRICAL-esMX-DX-51-C.wav").0, "sound_stems")
        XCTAssertEqual(suggest("MIPELI-OTT-xx-ATMOS-ADM-MIX.wav").0, "sound_immersive")
        XCTAssertEqual(suggest("MIPELI-THEATRICAL-TXL-4KDCI-ACES.0091233.exr").0, "picture_textless")
        XCTAssertEqual(suggest("MIPELI-THEATRICAL-DSM-4KDCI-ACES.0086400.exr").0, "picture_dsm")
    }

    func testEverydayNames() {
        XCTAssertEqual(suggest("35DIAS_PROXY_TC.mov").0, "picture_proxy")
        XCTAssertEqual(suggest("35DIAS DIALOGOS.wav").0, "sound_dialogue")
        XCTAssertEqual(suggest("corte final.edl").0, "docs_edl")
        XCTAssertEqual(suggest("35D_CAST.pdf").0, "docs_cast_sheet")
        XCTAssertEqual(suggest("Cue Sheet Musica.xlsx").0, "docs_cue_sheet")
        XCTAssertEqual(suggest("guion.fdx").0, "docs_script")
        XCTAssertEqual(suggest("look.clf").0, "color_kit")
        XCTAssertNil(suggest("notas.zip").0)
    }

    func testSubtitleLanguage() {
        XCTAssertEqual(suggest("MIPELI-THEATRICAL-esMX-SUB.ttml").0, "subs")
        XCTAssertEqual(suggest("MIPELI-THEATRICAL-esMX-SUB.ttml").1, "es-MX")
        XCTAssertEqual(suggest("pelicula_en.srt").1, "en")
        XCTAssertEqual(suggest("subs.srt", ["01-SUBTITLES", "pt-BR"]).1, "pt-BR")
        // "PM" o "ME" en mayúsculas no se confunden con idiomas
        XCTAssertNil(SlotSuggester.detectLanguage(in: ["MIPELI-PM-51-L"]))
    }

    func testRealDeliveryNames() {
        // Nombres reales de una entrega de stems y subtítulos (prueba del 2026-11-28)
        XCTAssertEqual(suggest("35_dias_longplay_v01_DIAStem_Nearfield_6ch_48k_24b_24.L.wav").0, "sound_stems")
        XCTAssertEqual(suggest("35_dias_longplay_v01_MXStem_Nearfield_6ch_48k_24b_24.LFE.wav").0, "sound_stems")
        XCTAssertEqual(suggest("35_dias_longplay_v01_FXStem_Nearfield_6ch_48k_24b_24.Rs.wav").0, "sound_stems")
        let srt = suggest("be2470b7b_35D_LOCKED02_20260929_ENG_SUBS.srt")
        XCTAssertEqual(srt.0, "subs")
        XCTAssertEqual(srt.1, "en")
    }

    func testNormalizeLanguage() {
        XCTAssertEqual(SlotSuggester.normalizeLanguage("ENG"), "en")
        XCTAssertEqual(SlotSuggester.normalizeLanguage("es_mx"), "es-MX")
        XCTAssertEqual(SlotSuggester.normalizeLanguage("ESMX"), "es-MX")
        XCTAssertEqual(SlotSuggester.normalizeLanguage("LAS"), "es-419")
        XCTAssertEqual(SlotSuggester.normalizeLanguage("pt-BR"), "pt-BR")
        XCTAssertEqual(SlotSuggester.normalizeLanguage(" "), "")
    }

    func testOnlySuggestsAvailableSlots() {
        let result = SlotSuggester.suggest(fileName: "a.srt", availableSlots: ["docs_edl"])
        XCTAssertNil(result.slot)
    }
}

final class UploadMetadataTests: XCTestCase {
    func testHeaderIsBase64Pairs() {
        let meta = UploadMetadata(projectID: "p1", slot: "subs", filename: "a b.srt", sha256: String(repeating: "a", count: 64),
                                  operatorName: "op@oxido.tv", language: "es-MX")
        let pairs = Dictionary(uniqueKeysWithValues: meta.header.split(separator: ",").map { pair -> (String, String) in
            let parts = pair.split(separator: " ")
            let value = String(data: Data(base64Encoded: String(parts[1]))!, encoding: .utf8)!
            return (String(parts[0]), value)
        })
        XCTAssertEqual(pairs["filename"], "a b.srt")
        XCTAssertEqual(pairs["language"], "es-MX")
        XCTAssertNil(pairs["version_id"])
        XCTAssertEqual(meta.resumeKey, "p1|subs|" + String(repeating: "a", count: 64))
    }
}

final class ManifestTests: XCTestCase {
    func testDecodesRockyManifestAndDetectsDuplicates() throws {
        let json = """
        {"ok":true,"slots":[{"id":"subs","group":"subs","label":"Subtitles","folder":"04-SUBS","level":"recommended",
        "multiple":true,"per_language":true,"exts":["srt"],"state":"received",
        "files":[{"id":"f1","rel_path":"04-SUBS/es/a.srt","size":10,"sha256":"abc","status":"received"}]}],
        "summary":{"required_missing":2,"received_slots":1,"total_slots":23,"files":1},"inbox_pending":[]}
        """
        let manifest = try JSONDecoder().decode(Manifest.self, from: Data(json.utf8))
        XCTAssertTrue(manifest.alreadyReceived(slotID: "subs", sha256: "abc"))
        XCTAssertFalse(manifest.alreadyReceived(slotID: "subs", sha256: "other"))
        XCTAssertEqual(manifest.slots.first?.receivedFiles.first?.fileName, "a.srt")
    }
}
