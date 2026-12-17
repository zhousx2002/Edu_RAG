import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'

import pickle
import numpy as np
from sentence_transformers import SentenceTransformer
import faiss
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyPDFLoader, TextLoader, Docx2txtLoader
import dashscope
from dashscope import Generation

# 配置API密钥 
DASHSCOPE_API_KEY = os.environ.get("DASHSCOPE_API_KEY")
dashscope.api_key = DASHSCOPE_API_KEY

class SimpleRAG:
    def __init__(self):
        print("正在加载嵌入模型...")
        self.embedding_model = SentenceTransformer('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')
        self.vector_index = None   # FAISS索引
        self.chunks = []           # 文本块列表
        self.metadata = []         # 元数据列表
    
    def load_documents(self, folder_path):
        """加载docs文件夹中的所有文档"""
        all_docs = []
        for filename in os.listdir(folder_path):
            filepath = os.path.join(folder_path, filename)
            try:
                if filename.endswith('.pdf'):
                    loader = PyPDFLoader(filepath)
                    pages = loader.load()
                    all_docs.extend(pages)
                    print(f"✓ 加载PDF: {filename}")
                elif filename.endswith('.txt'):
                    loader = TextLoader(filepath, encoding='utf-8')
                    docs = loader.load()
                    all_docs.extend(docs)
                    print(f"✓ 加载TXT: {filename}")
                elif filename.endswith('.docx'):
                    loader = Docx2txtLoader(filepath)
                    docs = loader.load()
                    all_docs.extend(docs)
                    print(f"✓ 加载DOCX: {filename}")
            except Exception as e:
                print(f"✗ 加载失败 {filename}: {e}")
        return all_docs
    
    def split_documents(self, documents):
        """把长文档切成小块"""
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=800,
            chunk_overlap=100,
            separators=["\n\n", "\n", "。", "；", "！", "？"]
        )
        return splitter.split_documents(documents)
    
    def build_index(self, docs_folder):
        """构建向量索引（离线运行一次）"""
        print("开始构建知识库...")
        raw_docs = self.load_documents(docs_folder)
        if not raw_docs:
            print("错误：docs文件夹中没有找到任何文档！")
            return False
        
        split_docs = self.split_documents(raw_docs)
        print(f"文档已切分成 {len(split_docs)} 个文本块")
        
        # 保存文本块和来源信息
        self.chunks = []
        self.metadata = []
        for i, doc in enumerate(split_docs):
            self.chunks.append(doc.page_content)
            self.metadata.append({
                "source": doc.metadata.get("source", f"文档片段{i}"),
                "index": i
            })
        
        # 生成向量
        print("正在生成向量，请稍等...")
        embeddings = self.embedding_model.encode(
            self.chunks,
            normalize_embeddings=True,
            show_progress_bar=True
        )
        
        # 构建FAISS索引
        dim = embeddings.shape[1]
        self.vector_index = faiss.IndexFlatIP(dim)  # 内积索引
        self.vector_index.add(embeddings.astype(np.float32))
        
        # 保存到磁盘
        with open("rag_index.pkl", "wb") as f:
            pickle.dump({
                "index": self.vector_index,
                "chunks": self.chunks,
                "metadata": self.metadata
            }, f)
        print(f"知识库构建完成！共 {len(self.chunks)} 个文本块，已保存到 rag_index.pkl")
        return True
    
    def load_index(self):
        """加载已有的索引（在线问答时使用）"""
        if not os.path.exists("rag_index.pkl"):
            print("索引文件不存在，请先运行 build_index")
            return False
        with open("rag_index.pkl", "rb") as f:
            data = pickle.load(f)
        self.vector_index = data["index"]
        self.chunks = data["chunks"]
        self.metadata = data["metadata"]
        print(f"加载索引成功，共 {len(self.chunks)} 个文本块")
        return True
    
    def retrieve(self, query, top_k=5):
        """检索最相关的文本块"""
        query_vec = self.embedding_model.encode([query], normalize_embeddings=True)
        scores, indices = self.vector_index.search(query_vec.astype(np.float32), top_k)
        results = []
        for i, idx in enumerate(indices[0]):
            if idx != -1:
                results.append({
                    "content": self.chunks[idx],
                    "source": self.metadata[idx]["source"],
                    "score": float(scores[0][i])
                })
        return results
    
    def answer(self, question):
        """RAG问答主函数：检索 + 调用大模型生成答案"""
        # 1. 检索
        retrieved = self.retrieve(question)
        if not retrieved:
            return "抱歉，知识库中没有找到与您问题相关的信息。"
        
        # 2. 构造上下文
        context = "\n\n---\n\n".join([item["content"] for item in retrieved])
        sources = [item["source"] for item in retrieved]
        
        # 3. 构造提示词
        prompt = f"""你是一个专业的教育咨询助手。请基于下面【参考资料】中的内容，回答用户的问题”。

【参考资料】
{context}

【用户问题】：{question}

要求：
- 只基于参考资料回答，不要编造信息
- 如果参考资料中没有相关信息，明确说“您好，知识库中没有找到相关信息”
- 回答要简洁、清晰、有条理

【回答】："""

        # 4. 调用通义千问
        try:
            response = Generation.call(
                model='qwen-turbo',
                prompt=prompt,
                temperature=0.3,
                max_tokens=800
            )
            if response.status_code == 200:
                answer = response.output.text
                # 答案末尾参考来源
                # source_str = "\n\n📚 参考来源：" + ", ".join(sources)
                # return answer + source_str
                return answer
            else:
                return f"大模型调用失败：{response.message}"
        except Exception as e:
            return f"发生错误：{str(e)}"

# 测试代码
if __name__ == "__main__":
    rag = SimpleRAG()
    # 先构建索引把docs文件夹里的文档都处理一遍
    success = rag.build_index("../docs")  
    if success:
        print("\n======= 测试问答 =======")
        test_q = "软件工程专业需要修读哪些核心课程？"
        print(f"问：{test_q}")
        print(f"答：{rag.answer(test_q)}")