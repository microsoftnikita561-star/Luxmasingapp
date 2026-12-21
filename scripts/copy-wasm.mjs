import { cpSync, mkdirSync } from 'node:fs';
const src = 'node_modules/@mediapipe/tasks-vision/wasm';
mkdirSync('public/wasm', { recursive: true });
cpSync(src, 'public/wasm', { recursive: true });
console.log('MediaPipe wasm copied to public/wasm');

// TensorFlow.js для страницы «Морок» (public/morok) — она не проходит через сборщик
mkdirSync('public/morok/vendor', { recursive: true });
cpSync('node_modules/@tensorflow/tfjs/dist/tf.es2017.min.js', 'public/morok/vendor/tf.es2017.min.js');
console.log('TensorFlow.js copied to public/morok/vendor');
