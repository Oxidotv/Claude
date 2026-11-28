import Foundation

/// Propone la casilla del packing list y el idioma a partir del nombre del archivo y de la
/// carpeta de la que viene. El operador siempre puede cambiarla antes de enviar.
public enum SlotSuggester {
    static let languages: Set<String> = ["es", "en", "pt", "fr", "de", "it", "ja", "ko", "zh", "ca", "eu", "gl", "ru", "ar", "hi", "nl"]

    /// Palabras del nombre en mayúsculas: "MIPELI-THEATRICAL-esMX-PM-51-L.wav" -> ["MIPELI", "THEATRICAL", "ESMX", "PM", "51", "L"]
    static func tokens(_ name: String) -> Set<String> {
        let stem = (name as NSString).deletingPathExtension
        return Set(stem.uppercased().split { !$0.isLetter && !$0.isNumber && $0 != "&" }.map(String.init))
    }

    public static func suggest(fileName: String, parentFolders: [String] = [], availableSlots: Set<String>) -> (slot: String?, language: String?) {
        let ext = (fileName as NSString).pathExtension.lowercased()
        var words = tokens(fileName)
        for folder in parentFolders { words.formUnion(tokens(folder)) }
        let candidate = slot(ext: ext, words: words)
        let chosen = candidate.flatMap { availableSlots.contains($0) ? $0 : nil }
        let perLanguage: Set<String> = ["subs", "sound_languages"]
        let language = chosen.map { perLanguage.contains($0) } == true ? detectLanguage(in: [fileName] + parentFolders) : nil
        return (chosen, language)
    }

    static func has(_ words: Set<String>, _ any: [String]) -> Bool { !words.isDisjoint(with: any) }

    /// Alguna palabra CONTIENE el fragmento: "DIAStem", "MXStem" -> "STEM".
    static func contains(_ words: Set<String>, _ fragments: [String]) -> Bool {
        words.contains { word in fragments.contains { word.contains($0) } }
    }

    /// Códigos ISO 639-2 de tres letras (habituales en nombres de entrega) -> BCP-47.
    static let threeLetter: [String: String] = [
        "ENG": "en", "SPA": "es", "ESP": "es", "LAS": "es-419", "CAS": "es-ES", "POR": "pt", "BRA": "pt-BR",
        "FRA": "fr", "FRE": "fr", "DEU": "de", "GER": "de", "ITA": "it", "JPN": "ja", "KOR": "ko",
        "ZHO": "zh", "CHI": "zh", "CAT": "ca", "RUS": "ru", "ARA": "ar", "HIN": "hi", "NLD": "nl", "DUT": "nl",
    ]

    /// Normaliza lo que escriba el operador a BCP-47: "ENG" -> "en", "es_mx"/"ESMX" -> "es-MX".
    public static func normalizeLanguage(_ raw: String) -> String {
        let text = raw.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty else { return "" }
        if let mapped = threeLetter[text.uppercased()] { return mapped }
        let parts = text.replacingOccurrences(of: "_", with: "-").split(separator: "-").map(String.init)
        if parts.count == 1, parts[0].count == 4, languages.contains(parts[0].prefix(2).lowercased()) {
            return "\(parts[0].prefix(2).lowercased())-\(parts[0].suffix(2).uppercased())"  // ESMX -> es-MX
        }
        guard let first = parts.first else { return text }
        let language = threeLetter[first.uppercased()].map { String($0.prefix(2)) } ?? first.lowercased()
        let rest = parts.dropFirst().map { $0.count == 2 ? $0.uppercased() : $0 }
        return ([language] + rest).joined(separator: "-")
    }

    static func slot(ext: String, words: Set<String>) -> String? {
        switch ext {
        case "srt", "ttml", "vtt", "scc", "stl", "dfxp":
            return "subs"
        case "edl", "aaf":
            return "docs_edl"
        case "fdx":
            return "docs_script"
        case "clf", "cdl", "ccc", "amf", "ctl", "cube":
            return "color_kit"
        case "xml":
            if has(words, ["SUB", "SUBS", "SUBTITLE", "SUBTITLES", "SUBTITULOS", "CC", "SDH", "FN"]) { return "subs" }
            if has(words, ["EDL", "CONFORM", "CUT", "TIMELINE", "XML"]) { return "docs_edl" }
            if has(words, ["CPL", "PKL", "ASSETMAP", "VOLINDEX", "OPL"]) { return has(words, ["DCP"]) ? "picture_dcp" : "picture_imf" }
            return nil
        case "wav", "bwf", "w64", "rf64", "atmos":
            if ext == "atmos" || has(words, ["ATMOS", "ADM", "IMMERSIVE", "714"]) { return "sound_immersive" }
            if has(words, ["PM", "PRINTMASTER", "MIX", "FINALMIX"]) { return "sound_printmaster" }
            if has(words, ["ME", "M&E", "MANDE"]) { return "sound_me" }
            if has(words, ["AD", "AUDIODESCRIPTION", "AUDIODESCRIPCION"]) { return "sound_ad" }
            if has(words, ["DX", "MX", "FX", "FL", "STEMS", "FOLEY"]) || contains(words, ["STEM"]) { return "sound_stems" }
            if has(words, ["DIALOGUE", "DIALOG", "DIALOGO", "DIALOGOS", "DIALOGS"]) { return "sound_dialogue" }
            if has(words, ["DUB", "DOBLAJE", "DUBBING"]) { return "sound_languages" }
            return nil
        case "mov", "mp4", "mxf", "m4v":
            if has(words, ["TXL", "TEXTLESS"]) { return "picture_textless" }
            if has(words, ["HDR", "SDR", "DOVI", "DOLBYVISION"]) { return "picture_hdr_sdr" }
            if ext == "mxf" && has(words, ["IMF", "IMP"]) { return "picture_imf" }
            if ext == "mxf" && has(words, ["DCP"]) { return "picture_dcp" }
            if has(words, ["TRAILER", "TEASER", "PROMO", "EPK"]) { return "promo" }
            return "picture_proxy"
        case "dpx", "exr", "tif", "tiff":
            if has(words, ["TXL", "TEXTLESS"]) { return "picture_textless" }
            if has(words, ["REF", "REFERENCE", "CHART", "CARTA"]) { return "color_kit" }
            if has(words, ["STILL", "STILLS", "KEYART", "POSTER"]) { return "promo" }
            return "picture_dsm"
        case "pdf":
            if has(words, ["CAST", "ACTORES", "REPARTO", "ELENCO", "ACTORS"]) { return "docs_cast_sheet" }
            if has(words, ["CUE", "CUESHEET", "MUSIC", "MUSICA"]) { return "docs_cue_sheet" }
            if has(words, ["CREDITS", "CREDITOS", "CREDIT"]) { return "docs_credits" }
            if has(words, ["SCRIPT", "GUION", "GUIÓN", "LIBRETO"]) { return "docs_script" }
            if has(words, ["CONTRACT", "CONTRATO", "LICENSE", "LICENCIA", "CHAIN", "TITLE", "EO"]) { return "legal" }
            if has(words, ["QC", "REPORT", "REPORTE", "INFORME", "TRANSMITTAL"]) { return "docs_reports" }
            return nil
        case "xlsx", "xls", "csv":
            if has(words, ["CUE", "CUESHEET", "MUSIC", "MUSICA"]) { return "docs_cue_sheet" }
            if has(words, ["CREDITS", "CREDITOS", "CREDIT"]) { return "docs_credits" }
            return "docs_reports"
        case "docx", "txt":
            if has(words, ["CREDITS", "CREDITOS", "CREDIT"]) { return "docs_credits" }
            if has(words, ["SCRIPT", "GUION", "LIBRETO"]) { return "docs_script" }
            return "docs_reports"
        case "jpg", "jpeg", "png", "psd":
            return "promo"
        default:
            return nil
        }
    }

    /// Detecta "es", "es-MX", "esMX" o "es_MX" como palabra suelta en el nombre o la carpeta.
    public static func detectLanguage(in names: [String]) -> String? {
        let pattern = try! NSRegularExpression(pattern: "(?:^|[^A-Za-z])([a-z]{2})(?:[-_]?([A-Z]{2}))?(?=[^A-Za-z]|$)")
        for name in names {
            let stem = (name as NSString).deletingPathExtension
            let range = NSRange(stem.startIndex..., in: stem)
            for match in pattern.matches(in: stem, range: range) {
                guard let langRange = Range(match.range(at: 1), in: stem) else { continue }
                let lang = String(stem[langRange])
                guard languages.contains(lang) else { continue }
                if let regionRange = Range(match.range(at: 2), in: stem) {
                    return "\(lang)-\(stem[regionRange])"
                }
                return lang
            }
            // Códigos de tres letras en mayúsculas como palabra suelta: "..._ENG_SUBS", "SPA".
            for word in tokens(name) {
                if let mapped = threeLetter[word] { return mapped }
            }
        }
        return nil
    }
}
