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

// Two knobs that grow with the host. Defaults sized for local dev
// (Apple Silicon, ~4 cores allocatable to stt). Production (Hetzner
// CPX41 = 8 vCPU + 16 GB) overrides via env in docker-compose.prod.yml:
//
//   ACTIX_WORKERS         dev=2 | prod=4
//     Number of actix-web worker threads. Each worker cold-loads its
//     own ~400 MB whisper inference state on first request; pinning
//     low keeps cold-start tax bounded. Production box has the cores
//     and RAM headroom for 4.
//
//   WHISPER_THREADS       dev=4 | prod=8
//     Threads per inference call (set_n_threads). whisper.cpp scales
//     sublinearly past 4-6 threads; 8 is the sweet spot on CPX41.
fn actix_workers() -> usize {
    env::var("ACTIX_WORKERS")
        .ok()
        .and_then(|s| s.parse().ok())
        .unwrap_or(2)
}

fn whisper_threads() -> i32 {
    env::var("WHISPER_THREADS")
        .ok()
        .and_then(|s| s.parse().ok())
        .unwrap_or_else(|| cmp::min(4, num_cpus::get() as i32))
}

fn build_params() -> FullParams<'static, 'static> {
    // BeamSearch with beam_size=3. Was 5 (whisper.cpp default); dropped
    // to 3 as a speed pass — empirically ~40% faster STT for marginal
    // accuracy loss, and STT is the dominant per-clip latency in the
    // pipeline. Bump back to 5 if accuracy regresses on real workloads.
    let mut params = FullParams::new(SamplingStrategy::BeamSearch {
        beam_size: 3,
        patience: -1.0,
    });
    params.set_n_threads(whisper_threads());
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
    params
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

    let mut state = WHISPER.create_state().expect("failed to create state");
    state
        .full(build_params(), &audio_data[..])
        .expect("failed to run model");

    let result: String = state.as_iter().map(|s| s.to_string()).collect();

    Ok(result)
}

/// Run a single dummy inference at startup so the whisper.cpp model
/// weights + per-state KV/compute buffers are paged in before the
/// first real client request arrives. Without this, the first ~N
/// requests (one per actix worker) each pay a 5-15 s cold-load cost.
fn prewarm() {
    log::info!("pre-warming whisper model + initial state...");
    let t0 = std::time::Instant::now();
    // Touching WHISPER triggers lazy_static initialization (model
    // weights -> RAM, ~2 GB).
    let mut state = WHISPER.create_state().expect("failed to create warmup state");
    // 1 second of silence at 16 kHz mono — minimum we need to exercise
    // the encode + decode pipeline. Whisper's no_speech_thold will
    // immediately reject it (no transcript), but the inference path is
    // walked end-to-end which is what warms the buffers.
    let dummy: Vec<f32> = vec![0.0; 16_000];
    if let Err(e) = state.full(build_params(), &dummy[..]) {
        log::warn!("warmup inference failed (continuing anyway): {e}");
    }
    log::info!("whisper warm in {:.1}s", t0.elapsed().as_secs_f32());
    // INITIAL_PROMPT touched as a side effect of build_params(); access
    // here just to make the dependency explicit and force the
    // lazy_static to materialize at boot rather than first request.
    let _ = INITIAL_PROMPT.len();
}

#[actix_web::main]
async fn main() -> std::io::Result<()> {
    simple_logger::init_with_env().unwrap();

    match env::var("MODEL_PATH") {
        Ok(_) => (),
        Err(_) => panic!("MODEL_PATH is not set in env"),
    }

    prewarm();

    let workers = actix_workers();
    log::info!(
        "Starting server at http://0.0.0.0:8000 (workers={workers}, whisper_threads={threads})",
        workers = workers,
        threads = whisper_threads(),
    );

    HttpServer::new(move || App::new().service(web::resource("/").route(web::post().to(upload))))
        .workers(workers)
        .bind("0.0.0.0:8000")?
        .run()
        .await
}
