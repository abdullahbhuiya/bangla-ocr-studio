#!/bin/bash
# Makes ben_plus.traineddata. Needs Linux with Tesseract's training tools:
#   sudo apt install tesseract-ocr libtesseract-dev fonts-beng-extra fonts-lohit-beng-bengali fonts-freefont-ttf
# and in this folder:
#   best/      ben.traineddata from tessdata_best, with tessdata's "configs" folder
#   langdata/  ben/, Bengali.unicharset, Latin.unicharset, Common.unicharset and radical-stroke.txt from langdata_lstm
#   fonts/     the fonts named in fonts.txt
set -e
cd "$(dirname "$0")"
export TESSDATA_PREFIX=$PWD/best OMP_THREAD_LIMIT=${THREADS:-2}
mkdir -p text images model checkpoints

number=0
while IFS= read -r font; do
  number=$((number + 1)); name=${font// /_}
  python3 make_text.py langdata/ben/ben.training_text 800 "text/$name.txt" $((100 + number))
  text2image --fonts_dir fonts --font "$font" --text "text/$name.txt" --outputbase "images/$name" --ptsize 12 \
    --leading 32 --exposure $((number % 3 - 1)) --xsize 3600 --ysize 4800 --unicharset_file langdata/Bengali.unicharset
done < fonts.txt

# Add the new letters to the alphabet of the official model.
combine_tessdata -u best/ben.traineddata model/ben.
unicharset_extractor --output_unicharset model/new.unicharset --norm_mode 2 images/*.box
merge_unicharsets model/ben.lstm-unicharset model/new.unicharset model/all.unicharset
combine_lang_model --input_unicharset model/all.unicharset --script_dir langdata --words langdata/ben/ben.wordlist \
  --numbers langdata/ben/ben.numbers --puncs langdata/ben/ben.punc --pass_through_recoder --output_dir model --lang ben_plus
# The official configuration also loads the English model. This one must not.
combine_tessdata -e best/ben.traineddata model/ben.config
grep -v sublangs model/ben.config > model/ben_plus.config
combine_tessdata -o model/ben_plus/ben_plus.traineddata model/ben_plus.config

for box in images/*.box; do tesseract "${box%.box}.tif" "${box%.box}" --psm 6 lstm.train; done
ls "$PWD"/images/*.lstmf > model/list.txt

# Large steps first, then small ones. "--reset_learning_rate" makes the new rate count and restarts the counter.
# After 4,700 small steps pages in unseen fonts stopped getting better, so more training does not help.
train() {
  lstmtraining --traineddata model/ben_plus/ben_plus.traineddata --train_listfile model/list.txt \
    --model_output "checkpoints/$1" --reset_learning_rate --learning_rate "$2" --max_iterations "$3" \
    --target_error_rate 0.0005 "${@:4}"
}
combine_tessdata -e best/ben.traineddata model/ben.lstm
train start 0.0001 1700 --continue_from model/ben.lstm --old_traineddata best/ben.traineddata
train middle 0.0006 9000 --continue_from checkpoints/start_checkpoint
train final 0.00015 4700 --continue_from checkpoints/middle_checkpoint

lstmtraining --stop_training --continue_from checkpoints/final_checkpoint \
  --traineddata model/ben_plus/ben_plus.traineddata --model_output ben_plus.traineddata
