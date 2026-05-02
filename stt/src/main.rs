use actix_web::{web, App, HttpServer, Result};
use futures::StreamExt;
use num_cpus;
use std::cmp;
use std::env;
use std::io::Cursor;
use whisper_rs::{FullParams, SamplingStrategy, WhisperContext, WhisperContextParameters};

#[macro_use]
extern crate lazy_static;

// Default initial-prompt biasing whisper toward the vocabulary used in
// Rashad Khalifa's "Quran: The Final Testament" English translation.
// This is the dominant register in WikiSubmission discussions, where
// the bot is deployed. Override with the STT_INITIAL_PROMPT env var.
//
// Token budget for whisper initial prompts is ~244 tokens; this is ~110.
const DEFAULT_INITIAL_PROMPT: &str = "A talk about the Quran: The Final Testament, \
the English translation by Rashad Khalifa. Terms include GOD, Submission, Submitter, \
Submitters, sura, ayah, verse, salat, zakat, hajj, Ramadan, Bismillah, Most Gracious, \
Most Merciful, Code 19, Mathematical Miracle, Messenger of the Covenant. \
Prophets Muhammad, Abraham, Moses, Jesus, Mary, Aaron, David, Solomon, Jacob, Joseph, \
Adam, Noah, Lot, Ishmael, Job, Zachariah, John, Elias. Concepts: idol worship, \
intercession, Satan, jinns, paradise, hell, hereafter, angels, righteous, righteousness, \
Day of Judgment, scripture, revelation, covenant, Hadith, Sunna, monotheism.";

lazy_static! {
    static ref WHISPER: WhisperContext = WhisperContext::new_with_params(
        env::var("MODEL_PATH")
            .expect("MODEL_PATH is not set in env")
            .as_str(),
        WhisperContextParameters::default()
    )
    .expect("failed to load model");
    static ref INITIAL_PROMPT: String =
        env::var("STT_INITIAL_PROMPT").unwrap_or_else(|_| DEFAULT_INITIAL_PROMPT.to_string());
}

async fn upload(mut payload: web::Payload) -> Result<String> {
    let mut body = web::BytesMut::new();
    while let Some(chunk) = payload.next().await {
        body.extend_from_slice(&chunk.unwrap());
    }
    let content = body.freeze();

    let mut reader = hound::WavReader::new(Cursor::new(content)).unwrap();
    let audio_data: Vec<f32> = reader
        .samples::<i16>()
        .filter_map(Result::ok)
        .map(|s| s as f32 / 32768.0)
        .collect();

    // BeamSearch (beam_size=5) is the whisper.cpp default for accuracy.
    // It's ~2x slower per request than Greedy{best_of:1}, but on the
    // dev box (native amd64 stt binary on Apple Silicon) we still come
    // in under 10s for typical 5-8s utterances, well within the
    // bot-side 90s timeout.
    let mut params = FullParams::new(SamplingStrategy::BeamSearch {
        beam_size: 5,
        patience: -1.0,
    });
    params.set_n_threads(cmp::min(4, num_cpus::get() as i32));
    // set_translate(true) was on before; dropped because all input is
    // already English (the bot pins target=spanish/arabic/sorani/
    // kurmanji on the MT side, never STT). Translate-mode is
    // pure overhead for English-in/English-out.
    params.set_language(Some("en"));
    // Bias the decoder toward Khalifa-translation vocabulary; helps
    // proper nouns + religious terms that whisper would otherwise
    // mishear or normalize away.
    params.set_initial_prompt(INITIAL_PROMPT.as_str());
    // Aggressively suppress whisper's silence-hallucination failure
    // mode. The default no_speech_thold (0.6) is too permissive for
    // VC audio where users frequently send short bursts followed by
    // breathing / room tone — whisper falls back on common YouTube
    // training-set phrases ("Thank you.", "Thanks for watching.",
    // ".") when it can't lock onto speech. 0.8 raises the bar so
    // segments are dropped earlier as no-speech rather than producing
    // garbage transcripts. The bot also has a hallucination
    // blocklist as a second-line defense in voice_recv/sink.py.
    params.set_no_speech_thold(0.8);
    // Reject low-confidence single tokens that would otherwise sneak
    // past the no-speech threshold — same hallucination class.
    params.set_logprob_thold(-1.0);
    params.set_print_special(false);
    params.set_print_progress(false);
    params.set_print_realtime(false);
    params.set_print_timestamps(false);

    let mut state = WHISPER.create_state().expect("failed to create state");
    state
        .full(params, &audio_data[..])
        .expect("failed to run model");

    let result: String = state.as_iter().map(|s| s.to_string()).collect();

    Ok(result)
}

#[actix_web::main]
async fn main() -> std::io::Result<()> {
    simple_logger::init_with_env().unwrap();

    match env::var("MODEL_PATH") {
        Ok(_) => (),
        Err(_) => panic!("MODEL_PATH is not set in env"),
    }

    log::info!("Starting server at http://127.0.0.1:8000");

    HttpServer::new(move || App::new().service(web::resource("/").route(web::post().to(upload))))
        .bind("0.0.0.0:8000")?
        .run()
        .await
}
