# 시드 1·2 렌더러 가중치 (등록 뒤 학습, 재현 때 이 파일을 쓴다)

학습: robust_test train_seed N (renderer.train, C.SEED = N, 같은 자료·설정). 마지막 에폭 검증 손실 seed1 1.3251, seed2 1.3245 (원래 1.3213).

- llm_lob/data/renderer/seed1/model.pt cb251156a8972d2ea22d094167275a29934c32cb
- llm_lob/data/renderer/seed1/values.npz cafbe7b4db870c8faa4cb5f6667143d3216ad768
- llm_lob/data/renderer/seed1/plan_scale.npy bb8fd8e0db5289fe525c360e728423102bc3154d
- llm_lob/data/renderer/seed2/model.pt 4706723fbb69cfffbd425a733bc0a72ffcd2eeba
- llm_lob/data/renderer/seed2/values.npz cafbe7b4db870c8faa4cb5f6667143d3216ad768
- llm_lob/data/renderer/seed2/plan_scale.npy bb8fd8e0db5289fe525c360e728423102bc3154d
